"""Default turn executor's stream contract."""
from typing import Iterator, Literal, Protocol, TypedDict
from kayden_runtime import Data, protocol, stream
from kayden.modules.chatgpt.protocols import Usage
from kayden.modules.tools_service.protocols import Result


class Text(TypedDict):
    kind: Literal["text"]
    text: str


class Started(TypedDict):
    kind: Literal["tool_started"]
    call_id: str
    name: str
    arguments: dict[str, Data]
    description: str | None


class Finished(TypedDict):
    kind: Literal["tool_finished"]
    call_id: str
    name: str
    result: Result
    description: str | None


@protocol(name="kayden.turn", version="1")
class Turn(Protocol):
    @stream
    def run(self, *, messages: list[dict[str, Data]]) -> Iterator[Text | Started | Finished | Usage]: ...
