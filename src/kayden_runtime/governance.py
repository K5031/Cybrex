"""Generic runtime governance contracts, independent of application UI."""

from typing import Protocol, TypedDict

from .protocols import Data, protocol, request


class Prompt(TypedDict):
    request_id: str
    operation_id: str
    label: str
    arguments: dict[str, Data]
    effects: list[str]
    origin: str
    explicit: bool
    preview_kind: str | None
    preview_title: str | None
    preview_content: str | None


@protocol(name="kayden.runtime.permission_prompt", version="1")
class PermissionPrompt(Protocol):
    @request
    def ask(self, *, prompt: Prompt) -> bool: ...


@protocol(name="kayden.runtime.diagnostics", version="1")
class Diagnostics(Protocol):
    @request
    def report(self, *, message: str) -> None: ...
