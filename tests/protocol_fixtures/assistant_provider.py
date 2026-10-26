"""Independent provider: deliberately imports no application package or peer."""
from typing import Iterator, Literal, Protocol, TypedDict
from kayden_runtime import Data, Offer, protocol, request, stream


class Delta(TypedDict):
    text: str
    kind: Literal["reasoning", "text"]


class Call(TypedDict):
    name: str
    arguments: str
    call_id: str
    kind: Literal["tool_call"]


class Accounting(TypedDict):
    usage: dict[str, Data]
    kind: Literal["usage"]


class EngineConfiguration(TypedDict):
    supports_tools: bool
    reports_usage: bool
    model_path: str | None
    model: str | None


@protocol(name="kayden.inference", version="2", description="Independently documented")
class EngineAgreement(Protocol):
    @request
    def configuration(self) -> EngineConfiguration: ...
    @request(errors=str)
    def select_model(self, *, model: str) -> None: ...
    @request
    def available_models(self) -> list[dict[str, str]]: ...
    @request
    def interrupt(self) -> None: ...
    @stream
    def stream(self, *, max_output_tokens: int | None = None,
               tools: list[dict[str, Data]] | None = None,
               messages: list[dict[str, Data]]) -> Iterator[Accounting | Call | Delta]: ...


class Provider:
    def offers(self):
        return (Offer(EngineAgreement, {
            "configuration": lambda: {"model": "independent", "model_path": None,
                "supports_tools": False, "reports_usage": True},
            "available_models": lambda: [{"id": "independent", "name": "Independent"}],
            "select_model": lambda model: None,
            "interrupt": lambda: None,
            "stream": lambda **kwargs: iter([{"kind": "text", "text": "independent answer"}]),
        }, attributes={"usage": "reported"}),)
