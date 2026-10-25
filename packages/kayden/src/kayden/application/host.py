"""Application-only presentation/configuration embedding of the neutral host."""

import threading

from kayden.modules.conversation.frontend import (
    ApplyModuleSelections, ControlsConfigured, FrontendAPI, InvokeControl, ModulesConfigured,
    PermissionRequested, ResolvePermission, StatusChanged,
)
from kayden_runtime.permissions import InvocationContext
from kayden_runtime.host import Runtime as HostRuntime
from kayden_runtime import ApplicationError, CompositionChanged


class Runtime(HostRuntime):
    """Default application's presentation adapter around the neutral host."""

    def __init__(self, modules, *, bindings=None, settings=None, manager=None):
        self._connections = []
        self._connection_owners = {}
        self._connection_lock = threading.RLock()
        self._permission_lock = threading.Lock()
        self._prompts = {}
        self._prompt_gate = threading.Lock()
        super().__init__(modules, bindings=bindings, settings=settings, manager=manager)

    @classmethod
    def from_config(cls, values=None):
        from kayden.application.configuration import load_runtime
        return load_runtime(values)

    def _report_error(self, message):
        self._publish(StatusChanged(message))

    def _after_swap(self):
        self._publish_controls()

    def _publish_controls(self):
        with self._connection_lock:
            connections = tuple(self._connection_owners.items())
        for connection, owner in connections:
            if owner is not None:
                addresses = self.communication.data_descriptors(owner, "controls", "controls")
                connection._publish(ControlsConfigured([
                    {**item["descriptor"], "id": item["id"], "address": item}
                    for item in addresses
                ]))

    def _close(self):
        if self._closed:
            return
        self._closing = True
        with self._permission_lock:
            for event, state in self._prompts.values():
                event.set()
        super()._close()
        with self._connection_lock:
            for connection in self._connections:
                connection._close()
            self._connections.clear()
            self._connection_owners.clear()

    def _publish(self, event):
        with self._connection_lock:
            connections = tuple(self._connections)
        for connection in connections:
            connection._publish(event)

    def _open_connection(self, handler, owner=None):
        def accept(command):
            if isinstance(command, ResolvePermission):
                self.resolve_permission(command.request_id, command.allow)
            elif isinstance(command, InvokeControl):
                threading.Thread(target=self._control_from_user,
                                 args=(owner, command), daemon=True).start()
            elif isinstance(command, ApplyModuleSelections):
                if self.manager is None:
                    raise RuntimeError("composition configuration is read-only")
                self.manager.apply(self, command.selections)
                self._publish(ModulesConfigured(self.manager.catalog(self)))
            else:
                try:
                    handler(command)
                except ApplicationError as error:
                    raise RuntimeError(error.payload) from None
        connection = FrontendAPI(accept)
        with self._connection_lock:
            self._connections.append(connection)
            self._connection_owners[connection] = owner
        return connection

    def _control_from_user(self, owner, command):
        try:
            with self.communication.activity():
                if owner is None or command.address is None or command.address.get("id") != command.control_id:
                    raise PermissionError("control is not from this connection's displayed snapshot")
                self.communication.invoke_data(owner, "controls", command.address, "invoke",
                    {"value": command.value}, None, invocation=InvocationContext("user", True))
                self.refresh_contributions()
        except Exception as error:
            self._publish(StatusChanged(f"[error] {error}"))

    def refresh_contributions(self):
        if not self._started or self._closed:
            raise RuntimeError("runtime is not active")
        with self.communication.activity():
            snapshot = self.communication.stage(self.modules, self.bindings)
            # Refresh data for the current generation; never replace owners here.
            self.communication.snapshot = snapshot
            self._publish_controls()
            self.communication.notify(CompositionChanged(self.communication.generation))
            self.communication.publish_contribution_changes()

    def _host_service(self, owner, operation, *args, **kwargs):
        registration = self.communication.registration(owner)
        if operation == "identity":
            return self.settings.get("assistant_name", "Kayden")
        if operation == "has_connections":
            with self._connection_lock:
                return bool(self._connections)
        if operation == "open_connection":
            if registration.id not in self._main_running:
                raise PermissionError("user connections require an active host-launched attachment")
            return self._open_connection(*args, owner=owner, **kwargs)
        if operation == "close_connection":
            connection = args[0]
            with self._connection_lock:
                if self._connection_owners.get(connection) != owner:
                    raise PermissionError("connection belongs to another owner")
                if connection in self._connections:
                    self._connections.remove(connection)
                self._connection_owners.pop(connection, None)
            connection._close()
            return None
        if operation == "catalog":
            return self.manager.catalog(self) if self.manager else []
        raise PermissionError(f"unknown host service: {operation}")

    def _ask_permission(self, request):
        interrupted = getattr(self.communication._local, "interrupt", None)
        with self._prompt_gate:
            with self._connection_lock:
                if not self._connections or self._closed or self._closing:
                    return False
            event, state = threading.Event(), {"allow": False}
            with self._permission_lock:
                self._prompts[request.request_id] = (event, state)
            preview = request.operation.preview
            self._publish(PermissionRequested(
                request.request_id, request.operation.id, request.operation.label,
                request.arguments, tuple(sorted(request.operation.effects)),
                request.context.origin, request.context.explicit,
                preview.kind if preview else None, preview.title if preview else None,
                preview.content if preview else None,
            ))
            try:
                while not event.wait(.1):
                    if self._closed or self._closing or (interrupted and interrupted()):
                        return False
                    with self._connection_lock:
                        if not self._connections:
                            return False
                return state["allow"]
            finally:
                with self._permission_lock:
                    self._prompts.pop(request.request_id, None)

    def resolve_permission(self, request_id, allow):
        if not isinstance(allow, bool):
            raise TypeError("permission response must be boolean")
        with self._permission_lock:
            if request_id not in self._prompts:
                raise ValueError("permission request is no longer active")
            event, state = self._prompts[request_id]
            state["allow"] = allow
            event.set()
