import threading
import pytest
from helpers import ControlModule, ControlConsumer, control_connection

from kayden.protocols.tools import ToolCatalog as TOOLS
from kayden.support.control_registration import ControlContribution
from kayden.protocols.presentation import PermissionRequested, ResolvePermission
from kayden.support.widget_commands import InvokeControl
from kayden_runtime import KaydenModule, Requirement, offer
from kayden.modules.tools_service import Module as Tools
from kayden.protocols.tools import ToolProvider
from kayden.support.tool_registration import tool_contributions
from kayden_runtime.permissions import InvocationContext, OperationDefinition
from kayden_runtime.governance import PermissionPrompt
from kayden.application.host import Runtime


def test_tool_contributions_use_the_host_broker():
    called = []

    class Protected(KaydenModule):
        def offers(self):
            return (offer(ToolProvider, self),)

        def contributions(self):
            return tool_contributions(__name__, self.schemas(), self.execute,
                                      operation=self.operation)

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


def test_declaring_an_unknown_host_service_does_not_create_a_connection():
    class Pretender(KaydenModule):
        host_services = frozenset({"open_connection"})

    with Runtime({"module": Pretender()}) as runtime:
        with pytest.raises(PermissionError, match="unknown host service"):
            runtime.communication.port("module").host("open_connection", lambda command: None)


def test_permission_prompt_is_an_ordinary_offer_without_a_ui_module():
    received = []

    class PromptProvider(KaydenModule):
        def offers(self):
            return (offer(PermissionPrompt, None, handlers={"ask": self.ask}),)

        def ask(self, prompt):
            received.append(prompt)
            return prompt["arguments"] == {"path": "one"}

    operation = OperationDefinition("test.write", "Write", default_decision="ask")
    with Runtime({"prompt": PromptProvider()}) as runtime:
        assert runtime.permissions.authorize(operation, {"path": "one"}, InvocationContext("model"))
        assert not runtime.permissions.authorize(operation, {"path": "two"}, InvocationContext("model"))
    assert [item["arguments"] for item in received] == [
        {"path": "one"}, {"path": "two"},
    ]


def test_missing_or_failing_prompt_provider_denies_without_a_ui_module():
    operation = OperationDefinition("test.write", "Write", default_decision="ask")

    class FailingPrompt(KaydenModule):
        def offers(self):
            return (offer(PermissionPrompt, self),)

        def ask(self, prompt):
            raise RuntimeError("broken")

    with Runtime({"other": KaydenModule()}) as runtime:
        assert not runtime.permissions.authorize(operation, {}, InvocationContext("model"))
    with Runtime({"prompt": FailingPrompt()}) as runtime:
        assert not runtime.permissions.authorize(operation, {}, InvocationContext("model"))
