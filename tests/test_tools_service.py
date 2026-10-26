import pytest

from helpers import tool_session
from kayden.support.tool_registration import ToolContribution
from kayden_runtime import ApplicationError, Contribution, KaydenModule, Offer, offer
from kayden.tools import ToolProvider, tool
from kayden.support.tool_registration import default_operation, tool_contributions
from kayden_runtime.permissions import OperationDefinition


class Tool(KaydenModule):
    def offers(self):
        return (offer(ToolProvider, self),)

    def contributions(self):
        return tool_contributions(__name__, self.schemas(), self.execute,
                                  operation=self.operation, describe=self.describe_activity)

    def operation(self, name, arguments):
        return default_operation(name, arguments)

    def describe_activity(self, name, arguments, state, result=None):
        return None

    def __init__(self, name="echo", result="ok", error=None):
        self.name, self.result, self.error = name, result, error
        self.stopped = False

    def schemas(self):
        return [{"type": "function", "function": {
            "name": self.name, "parameters": {"type": "object"},
        }}]

    def execute(self, name, arguments):
        if self.error:
            raise self.error
        return self.result

    def stop(self):
        self.stopped = True


class Contributor(KaydenModule):
    def offers(self):
        return (offer(ToolProvider, self),)

    def __init__(self, name, result="ok"):
        self.name, self.result = name, result
        self.stopped = False

    def contributions(self):
        return [ToolContribution(
            id=f"memory.test.{self.name}", name=self.name,
            schema={"type": "function", "function": {"name": self.name}},
            invoke=lambda arguments: self.result,
            operation=lambda arguments: OperationDefinition(f"tool.{self.name}", self.name),
            describe=lambda arguments, state, result=None: None,
        ).registration()]

    def stop(self):
        self.stopped = True


def test_combines_schemas_and_routes_execution():
    with tool_session(Tool("first", "one"), Tool("second", "two")) as (_host, tools):
        assert [schema["function"]["name"] for schema in tools.schemas()] == ["first", "second"]
        assert tools.execute("second", {}).content == "two"


def test_public_contribution_api_supports_a_tool_without_internal_builder():
    class PublicTool:
        def offers(self):
            return (Offer(ToolProvider, {}),)

        def contributions(self):
            def execute(*, arguments):
                name = arguments.get("name")
                if not isinstance(name, str):
                    raise ApplicationError("name must be text")
                return f"Hello, {name}."

            return (Contribution(
                ToolProvider, "tools", "example.greeting.hello",
                {"name": "hello", "schema": {"type": "function", "function": {
                    "name": "hello", "parameters": {"type": "object", "properties": {
                        "name": {"type": "string"}}, "required": ["name"]},
                }}},
                {"execute": execute,
                 "describe": lambda *, arguments, state, result=None: None},
            ),)

    with tool_session(PublicTool()) as (_host, tools):
        assert tools.execute("hello", {"name": "Ada"}).content == "Hello, Ada."
        assert tools.execute("hello", {}).is_error


def test_published_tool_builder_registers_one_schema_and_handler():
    class Greeting:
        def offers(self):
            return (Offer(ToolProvider, {}),)

        def contributions(self):
            return (tool("example.greeting.hello", {"type": "function", "function": {
                "name": "hello", "parameters": {"type": "object", "properties": {}},
            }}, lambda arguments: f"Hello, {arguments['name']}."),)

    with tool_session(Greeting()) as (_host, tools):
        assert tools.execute("hello", {"name": "Ada"}).content == "Hello, Ada."
        assert tools.execute("hello", {}).is_error


def test_rejects_duplicate_names():
    with pytest.raises(ValueError, match="duplicate tool name"):
        with tool_session(Tool("same"), Tool("same")):
            pass


def test_unknown_invalid_and_failed_tools_become_error_results():
    with tool_session(Tool(error=ValueError("bad input"))) as (_host, tools):
        assert tools.execute("missing", {}).is_error
        assert tools.execute("echo", []).is_error
        result = tools.execute("echo", {})
        assert result.is_error and "bad input" in result.content
    with tool_session(Tool(error=RuntimeError("private traceback"))) as (_host, tools):
        result = tools.execute("echo", {})
        assert result.is_error and "private traceback" not in result.content


def test_activity_description_is_owned_by_tool_with_generic_fallback():
    class Described(Tool):
        def describe_activity(self, name, arguments, state, result=None):
            return f"Custom {state} {arguments['subject']}"

    with tool_session(Described()) as (_host, tools):
        assert tools.describe_activity("echo", {"subject": "work"}, "running") == "Custom running work…"
    with tool_session(Tool()) as (_host, tools):
        assert tools.describe_activity("echo", {}, "finished") == "Finished Echo"


def test_host_owns_providers_not_the_tool_service():
    first, second = Tool("first"), Contributor("second")
    with tool_session(first, second) as (host, tools):
        host.swap({"tools": type(host.modules["tools"])()})
        assert tools.execute("second", {}).content == "ok"
        assert not first.stopped and not second.stopped
    assert first.stopped and second.stopped


def test_replaces_contributed_tools_atomically():
    old, new = Contributor("memory", "old"), Contributor("memory", "new")
    with tool_session(old) as (host, tools):
        host.swap({"provider-0": new})
        assert tools.execute("memory", {}).content == "new"
        assert old.stopped


def test_failed_contribution_snapshot_preserves_existing_routes():
    old, conflict = Contributor("memory", "old"), Contributor("owned", "conflict")
    with tool_session(Tool("owned"), old) as (host, tools):
        with pytest.raises(ValueError, match="duplicate tool name"):
            host.swap({"provider-1": conflict})
        assert tools.execute("memory", {}).content == "old"
        assert not old.stopped


def test_authorizes_at_execution_boundary_before_calling_tool():
    calls = []

    class Sensitive(Tool):
        def operation(self, name, arguments):
            return OperationDefinition("tool.erase", "Erase data", default_decision="ask")

        def execute(self, name, arguments):
            calls.append(arguments)
            return "erased"

    with tool_session(Sensitive("erase")) as (_host, tools):
        result = tools.execute("erase", {"target": "one"})
        assert result.is_error and "permission denied" in result.content
    assert calls == []
