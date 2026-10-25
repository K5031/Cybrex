import threading
import pytest
from helpers import ControlModule, ControlConsumer, control_connection

from kayden.modules.tools_service.protocols import ToolCatalog as TOOLS
from kayden.modules.conversation.controls import ControlContribution
from kayden.modules.conversation.frontend import InvokeControl, PermissionRequested, ResolvePermission
from kayden.modules.conversation.components import ToolInterface
from kayden_runtime import KaydenModule, Requirement
from kayden.modules.tools_service import Module as Tools
from kayden_runtime.permissions import OperationDefinition
from kayden.application.host import Runtime


def test_tool_contributions_use_the_host_broker():
    called = []

    class Protected(ToolInterface):
        def schemas(self):
            return [{"type": "function", "function": {"name": "protected"}}]

        def operation(self, name, arguments):
            return OperationDefinition("tool.protected", "Protected", default_decision="deny")

        def execute(self, name, arguments):
            called.append(arguments)
            return "done"

    class Caller(KaydenModule):
        requirements = {"tools": Requirement(TOOLS)}

    with Runtime({"tools": Tools(), "protected": Protected(), "caller": Caller()}) as runtime:
        result = runtime.communication.port("caller").call(
            "tools", "execute", name="protected", arguments={"path": "one"}
        )
        assert result["is_error"]
        assert "permission denied" in result["content"]
    assert called == []


def test_control_confirmation_uses_user_origin_and_exact_arguments():
    changed = threading.Event()
    received = []
    state = {"value": False}

    class Controls(ControlModule):

        def contributions(self):
            def invoke(value):
                state["value"] = value
                changed.set()
            return (ControlContribution(
                "example.mute", "Mute", "toggle", invoke, value=state["value"],
                operation=OperationDefinition("control.mute", "Mute", default_decision="ask"),
            ).registration(),)

    with Runtime({"audio": Controls(), "control-client": ControlConsumer()}) as runtime:
        connection = control_connection(runtime)

        def accept(event):
            if isinstance(event, PermissionRequested):
                received.append(event)
                connection.send(ResolvePermission(event.request_id, True))

        connection.subscribe(accept)
        connection.send(InvokeControl("audio/example.mute", True))
        assert changed.wait(1)
        with runtime.communication.publication():
            assert received[0].origin == "user"
            assert received[0].explicit
            assert received[0].arguments == {"args": (), "kwargs": {"value": True}}
            assert state["value"] is True


def test_declaring_a_host_service_cannot_forge_a_user_connection():
    class Pretender(KaydenModule):
        host_services = frozenset({"open_connection"})

    with Runtime({"module": Pretender()}) as runtime:
        with pytest.raises(PermissionError, match="host-launched attachment"):
            runtime.communication.port("module").host("open_connection", lambda command: None)
