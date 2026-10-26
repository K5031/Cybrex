"""Neutral module lifecycle host; application presentation is supplied outside it."""

import logging
import threading

from .composition import Composition, Port, Snapshot
from .governance import Diagnostics, PermissionPrompt
from .module import CompositionChanged
from .permissions import InvocationContext, OperationDefinition, PermissionBroker

log = logging.getLogger(__name__)


class Runtime:
    def __init__(self, modules, *, bindings=None, settings=None, manager=None, limits=None, ask=None):
        self.modules = dict(modules)
        self.bindings = dict(bindings or {})
        self.settings = dict(settings or {})
        self.manager = manager
        self._ask_delegate = ask
        self.communication = Composition(
            self._host_service,
            authorize=lambda operation, arguments: self.permissions.require(
                operation, arguments,
                getattr(self.communication._local, "permission_context", None) or InvocationContext("system")
            ),
            limits=limits,
        )
        self.permissions = PermissionBroker(
            ask=self._ask_permission, rules=self.settings.get("permissions", {})
        )
        self._ports = {}
        self._tasks = {}
        self._threads = {}
        self._started = False
        self._closed = False
        self._closing = False
        self._main_running = set()
        self._activating = set()
        self._mutation_lock = threading.RLock()

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *args):
        self.close()

    def _prepare(self, snapshot, changed):
        ports = {}
        tasks = {}
        try:
            self._collect_prepared(snapshot, changed, ports, tasks)
        except Exception:
            self._cancel_tasks(tasks)
            raise
        return ports, tasks

    @staticmethod
    def _cancel_tasks(tasks):
        for instance_id, owned in tasks.items():
            for task in owned:
                if task.stop:
                    try:
                        task.stop()
                    except Exception:
                        log.exception("Task cleanup failed: %s", instance_id)

    def _collect_prepared(self, snapshot, changed, ports, tasks):
        for instance_id in changed:
            registration = snapshot.modules.get(instance_id)
            if registration is None:
                continue
            port = Port(self.communication, registration.owner, staged=snapshot)
            attach = getattr(registration.module, "attach", None)
            if attach:
                attach(port)
            ports[instance_id] = port
            tasks[instance_id] = tuple(getattr(registration.module, "tasks", lambda: ())())
        for registration in snapshot.modules.values():
            validate = getattr(registration.module, "validate", None)
            if validate:
                validate(Port(self.communication, registration.owner, staged=snapshot))
        all_tasks = {**self._tasks, **tasks}
        all_tasks = {key: value for key, value in all_tasks.items() if key in snapshot.modules}
        if sum(task.main_thread for owned in all_tasks.values() for task in owned) > 1:
            raise ValueError("composition requires more than one main-thread event loop")

    def start(self):
        if self._closed:
            raise RuntimeError("runtime is closed")
        if self._started:
            return
        try:
            snapshot = self.communication.stage(self.modules, self.bindings)
            ports, tasks = self._prepare(snapshot, self.modules)
        except Exception:
            self.close()
            raise
        self.communication.activate(snapshot)
        for port in ports.values():
            port._staged = None
        self._ports, self._tasks = ports, tasks
        self._started = True
        try:
            failures = self._activate(self.modules)
            if failures:
                raise RuntimeError(f"module activation failed: {sorted(failures)}")
        except Exception:
            self.close()
            raise

    def _activate(self, instances):
        instances = tuple(instances)
        self._activating.update(instances)
        failures = {}
        # All ports are usable before any activation hook or task runs.
        for instance_id in instances:
            activate = getattr(self.modules[instance_id], "activate", None)
            if activate:
                try:
                    activate()
                except Exception as error:
                    owner = self.communication.snapshot.modules[instance_id].owner
                    self.communication._failed[owner] = error
                    failures[instance_id] = error
                    log.exception("Module activation failed: %s", instance_id)
                    self._report_error(f"[error] Module activation failed: {instance_id}")
        self.communication.publish_contribution_changes()
        for instance_id in instances:
            workers = []
            if self.communication.snapshot.modules[instance_id].owner in self.communication._failed:
                continue
            for task in self._tasks.get(instance_id, ()):
                if task.main_thread:
                    continue
                thread = threading.Thread(target=self._run_task,
                                          args=(instance_id, task, self.communication.snapshot.modules[instance_id].owner), daemon=True,
                                          name=f"kayden-{instance_id}")
                workers.append(thread)
                thread.start()
            self._threads[instance_id] = workers
        self._activating.difference_update(instances)
        return failures

    def _run_task(self, instance_id, task, owner):
        try:
            task.run()
        except Exception:
            current = self.communication.snapshot.modules.get(instance_id)
            if current and current.owner == owner:
                self.communication._failed[owner] = True
            log.exception("Module task failed: %s", instance_id)
            self._report_error(f"[error] Module task failed: {instance_id}")

    def run(self):
        self.start()
        attachments = [(instance_id, task) for instance_id, tasks in self._tasks.items()
                       for task in tasks if task.main_thread]
        for instance_id, task in attachments:
            if threading.current_thread() is not threading.main_thread():
                raise RuntimeError("main-loop tasks require the main thread")
            self._main_running.add(instance_id)
            try:
                task.run()
            finally:
                self._main_running.discard(instance_id)

    def swap(self, replacements, *, bindings=None, timeout=10):
        with self._mutation_lock:
            return self._swap(replacements, bindings=bindings, timeout=timeout)

    def instance_states(self):
        """Generic lifecycle facts; registration alone is not successful activation."""
        snapshot = self.communication.snapshot
        return {
            key: ("stopped" if self._closed else "stopping" if self._closing
                  else "failed" if registration and registration.owner in self.communication._failed
                  else "activating" if key in self._activating
                  else "active" if self._started and registration else "prepared")
            for key in tuple(self.modules)
            for registration in (snapshot.modules.get(key),)
        }

    def _swap(self, replacements, *, bindings=None, timeout=10):
        if not self._started or self._closing or self._closed:
            raise RuntimeError("runtime is not accepting composition changes")
        prospective = dict(self.modules)
        for instance_id, module in replacements.items():
            if module is None:
                prospective.pop(instance_id, None)
            else:
                prospective[instance_id] = module
        next_bindings = self.bindings if bindings is None else bindings
        changed = {key for key, value in replacements.items()
                   if value is not self.modules.get(key)}
        old = {key: self.modules.get(key) for key in changed}
        tasks = {}
        try:
            snapshot = self.communication.stage(prospective, next_bindings)
            ports, tasks = self._prepare(snapshot, changed)
            with self.communication.publication(timeout):
                for instance_id, module in old.items():
                    check = getattr(module, "can_detach", lambda: True)
                    if not check():
                        raise RuntimeError(f"{instance_id} has pending work; detach first")
                    if instance_id in self._main_running:
                        raise RuntimeError(f"{instance_id} requires its main-loop attachment to close first")
                self.communication.snapshot = snapshot
                self.communication.generation += 1
                self.modules = prospective
                self.bindings = dict(next_bindings)
                for key, port in ports.items():
                    port._staged = None
                    self._ports[key] = port
        except Exception:
            self._cancel_tasks(tasks)
            for key in changed:
                module = replacements.get(key)
                if module is not None:
                    self._stop(module)
            raise
        for key, module in old.items():
            for task in self._tasks.get(key, ()):
                if task.stop:
                    try:
                        task.stop()
                    except Exception:
                        log.exception("Task cleanup failed: %s", key)
            self._stop(module)
            for thread in self._threads.pop(key, ()):
                thread.join(timeout=2)
            self._tasks.pop(key, None)
            if key not in prospective:
                self._ports.pop(key, None)
        self._tasks.update(tasks)
        self._activate(key for key in changed if key in prospective)
        self._after_swap()
        self.communication.notify(CompositionChanged(self.communication.generation))
        return old

    @staticmethod
    def _stop(module):
        stop = getattr(module, "stop", None)
        if stop:
            try:
                stop()
            except Exception:
                log.exception("Module cleanup failed")

    def close(self):
        with self._mutation_lock:
            self._close()

    def _close(self):
        if self._closed:
            return
        self._closing = True
        self.communication.cancel_active()
        for module in self.modules.values():
            cancel = getattr(module, "cancel", None)
            if cancel:
                try:
                    cancel()
                except Exception:
                    log.exception("Module cancellation failed")
        with self.communication.publication(timeout=10):
            for instance_id, module in reversed(list(self.modules.items())):
                for task in self._tasks.get(instance_id, ()):
                    if task.stop:
                        try:
                            task.stop()
                        except Exception:
                            log.exception("Task cleanup failed: %s", instance_id)
                self._stop(module)
            self.communication.snapshot = Snapshot({}, {}, (), {})
            self._closed = True
        for threads in self._threads.values():
            for thread in threads:
                thread.join(timeout=2)

    def _report_error(self, message):
        log.error("%s", message)
        try:
            self.communication.call_governance(Diagnostics, "report", message=message)
        except LookupError:
            pass
        except Exception:
            log.exception("Diagnostic provider failed")

    def _after_swap(self):
        pass

    def refresh_contributions(self):
        if not self._started or self._closed:
            raise RuntimeError("runtime is not active")
        with self.communication.activity():
            self.communication.snapshot = self.communication.stage(self.modules, self.bindings)
            self.communication.notify(CompositionChanged(self.communication.generation))
            self.communication.publish_contribution_changes()

    def _host_service(self, owner, operation, *args, **kwargs):
        if operation == "setting":
            return self.settings.get(args[0], args[1] if len(args) > 1 else None)
        if operation == "catalog":
            return self.manager.catalog(self, *args, **kwargs) if self.manager else []
        if operation == "apply_composition":
            if self.manager is None:
                raise RuntimeError("composition configuration is read-only")
            self.permissions.require(
                OperationDefinition("composition.edit", "Change module composition"),
                {"change": args[0]}, InvocationContext("system"),
            )
            return self.manager.apply(self, args[0])
        if operation == "refresh_contributions":
            return self.refresh_contributions()
        raise PermissionError(f"unknown host service: {operation}")

    def _ask_permission(self, request):
        if self._ask_delegate:
            return bool(self._ask_delegate(request))
        preview = request.operation.preview
        prompt = {
            "request_id": request.request_id,
            "operation_id": request.operation.id,
            "label": request.operation.label,
            "arguments": request.arguments,
            "effects": sorted(request.operation.effects),
            "origin": request.context.origin,
            "explicit": request.context.explicit,
            "preview_kind": preview.kind if preview else None,
            "preview_title": preview.title if preview else None,
            "preview_content": preview.content if preview else None,
        }
        try:
            return bool(self.communication.call_governance(
                PermissionPrompt, "ask", prompt=prompt,
            ))
        except LookupError:
            return False
        except Exception:
            log.exception("Permission prompt provider failed")
            return False
