"""Inference vocabulary bundled with the provider, not with the host.

External providers may independently declare this complete protocol.
Provider-specific message, tool-schema and usage formats are bounded data.
"""
from typing import Iterator, Literal, Protocol, TypedDict
from kayden_runtime import Data, protocol, request, stream


class Text(TypedDict):
    kind: Literal["text", "reasoning"]
    text: str


class ToolCall(TypedDict):
    kind: Literal["tool_call"]
    call_id: str
    name: str
    arguments: str


class Usage(TypedDict):
    kind: Literal["usage"]
    usage: dict[str, Data]


InferenceEvent = Text | ToolCall | Usage


class InferenceConfiguration(TypedDict):
    model: str | None
    model_path: str | None
    reports_usage: bool
    supports_tools: bool


@protocol(name="kayden.inference", version="2")
class Inference(Protocol):
    @stream
    def stream(self, *, messages: list[dict[str, Data]],
               tools: list[dict[str, Data]] | None = None,
               max_output_tokens: int | None = None) -> Iterator[InferenceEvent]: ...

    @request
    def interrupt(self) -> None: ...

    @request
    def available_models(self) -> list[dict[str, str]]: ...

    @request(errors=str)
    def select_model(self, *, model: str) -> None: ...

    @request
    def configuration(self) -> InferenceConfiguration: ...
