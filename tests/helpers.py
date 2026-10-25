"""Exercise contributed tools through the actual composition and host broker."""

from contextlib import contextmanager
from dataclasses import asdict

from kayden.modules.tools_service.protocols import ToolCatalog as TOOLS
from kayden_runtime import KaydenModule, Requirement
from kayden.modules.tools_service import Module as ToolService
from kayden.application.host import Runtime
from kayden.modules.conversation.events import ToolResult
from kayden.modules.conversation.protocols import Controls
from kayden_runtime import offer


class ControlModule(KaydenModule):
    def offers(self):
        return (offer(Controls, self),)


class ControlConsumer(KaydenModule):
    requirements = {"controls": Requirement(Controls, many=True)}


def control_connection(host):
    owner = host.communication.snapshot.modules["control-client"].owner
    connection = host._open_connection(lambda command: None, owner=owner)
    host._publish_controls()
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
