"""Exercise contributed tools through the actual composition and host broker."""

from contextlib import contextmanager
from dataclasses import asdict
import threading

from kayden.protocols.tools import ToolCatalog as TOOLS
from kayden_runtime import DiscoverySubscription, KaydenModule, Requirement
from kayden_runtime.governance import PermissionPrompt
from kayden.modules.tools_service import Module as ToolService
from kayden.application.host import Runtime
from kayden.protocols.presentation import (
    ControlsConfigured,
    PermissionRequested,
    ResolvePermission,
    StatusChanged,
)
from kayden.support.widget_commands import InvokeControl
from kayden.support.widget_session import WidgetSession
from kayden.protocols.events import ToolResult
from kayden.protocols.conversation import Controls
from kayden_runtime import offer


class ControlModule(KaydenModule):
    def offers(self):
        return (offer(Controls, self),)


class ControlConsumer(KaydenModule):
    communication_mode = "dynamic"
    requirements = {"controls": Requirement(Controls, many=True)}

    def offers(self):
        return (offer(PermissionPrompt, self),)

    def contribution_subscriptions(self):
        return (DiscoverySubscription("controls", "controls", self._controls_changed),)

    def _controls_changed(self, snapshot):
        connection = getattr(self, "connection", None)
        if connection is not None:
            connection._publish(ControlsConfigured([
                {**item["descriptor"], "id": item["id"], "address": item}
                for item in snapshot.descriptors
            ]))

    def ask(self, prompt):
        connection = getattr(self, "connection", None)
        if connection is None:
            return False
        event, state = threading.Event(), {"allow": False}
        self._prompt = (prompt["request_id"], event, state)
        connection._publish(PermissionRequested(
            prompt["request_id"], prompt["operation_id"], prompt["label"],
            prompt["arguments"], tuple(prompt["effects"]), prompt["origin"],
            prompt["explicit"], prompt["preview_kind"],
            prompt["preview_title"], prompt["preview_content"],
        ))
        event.wait(1)
        self._prompt = None
        return state["allow"]

    def resolve(self, request_id, allow):
        pending, event, state = self._prompt
        if pending != request_id:
            raise ValueError("stale permission request")
        state["allow"] = allow
        event.set()


def control_connection(host):
    consumer = host.modules["control-client"]
    port = host.communication.port("control-client")
    def dispatch(command):
        if isinstance(command, ResolvePermission):
            consumer.resolve(command.request_id, command.allow)
        elif isinstance(command, InvokeControl):
            def invoke():
                try:
                    port.invoke_user_action("controls", command.address, "invoke", value=command.value)
                    host.refresh_contributions()
                except Exception as error:
                    connection._publish(StatusChanged(f"[error] {error}"))
            threading.Thread(target=invoke, daemon=True).start()
    connection = WidgetSession(dispatch)
    consumer.connection = connection
    host.refresh_contributions()
    return connection


class ToolClient:
    """Test-local DTO client; all execution still goes through validated ports."""
    def __init__(self, port):
        self.port = port

    def schemas(self):
        return self.port.call("tools", "schemas")

    def execute(self, name, arguments):
        if not isinstance(arguments, dict):
            return ToolResult("Tool error: arguments must be an object", True)
        return ToolResult(**self.port.call("tools", "execute", name=name, arguments=arguments))

    def describe_activity(self, name, arguments, state, result=None):
        return self.port.call("tools", "describe_activity", name=name, arguments=arguments,
                              state=state, result=asdict(result) if result else None)


class ToolCaller(KaydenModule):
    requirements = {"tools": Requirement(TOOLS)}


@contextmanager
def tool_session(*providers, rules=None):
    modules = {"tools": ToolService(), "caller": ToolCaller()}
    modules.update({f"provider-{index}": provider for index, provider in enumerate(providers)})
    with Runtime(modules, settings={"permissions": rules or {}}) as host:
        yield host, ToolClient(host.communication.port("caller"))


def run_tool(provider, name, arguments):
    with tool_session(provider) as (_host, tools):
        return tools.execute(name, arguments)
