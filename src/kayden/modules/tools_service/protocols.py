"""Tool discovery and tool-catalog protocols owned by their consumers/providers."""
from typing import Literal, Protocol, TypedDict
from kayden_runtime import Contributions, Data, protocol, request


class Result(TypedDict):
    content: str
    is_error: bool


class ToolInfo(TypedDict):
    name: str
    schema: dict[str, Data]


class ToolActions(Protocol):
    @request(errors=str)
    def execute(self, *, arguments: dict[str, Data]) -> str: ...
    @request
    def describe(self, *, arguments: dict[str, Data],
                 state: Literal["running", "finished", "failed"],
                 result: Result | None = None) -> str | None: ...


@protocol(name="kayden.tool_provider", version="1")
class ToolProvider(Protocol):
    tools: Contributions[ToolInfo, ToolActions]


@protocol(name="kayden.tools", version="1")
class ToolCatalog(Protocol):
    @request
    def schemas(self) -> list[dict[str, Data]]: ...
    @request
    def execute(self, *, name: str, arguments: dict[str, Data]) -> Result: ...
    @request
    def describe_activity(self, *, name: str, arguments: dict[str, Data],
                          state: Literal["running", "finished", "failed"],
                          result: Result | None = None) -> str: ...
