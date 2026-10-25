"""Protocols chosen by the bundled conversation/UI, not platform interfaces."""
from typing import Literal, Protocol, TypedDict
from kayden_runtime import Contributions, Data, Event, protocol, request


class Presentation(TypedDict):
    type: str
    data: dict[str, Data]


@protocol(name="kayden.conversation", version="1")
class Conversation(Protocol):
    updates: Event[Presentation]
    @request(errors=str)
    def connect(self) -> None: ...
    @request
    def disconnect(self) -> None: ...
    @request(errors=str)
    def command(self, *, command: Presentation) -> None: ...
    @request
    def submit(self, *, message: str, interrupt_active: bool = True) -> None: ...
    @request
    def interrupt(self) -> None: ...


class ControlInfo(TypedDict):
    id: str
    label: str
    kind: Literal["button", "toggle", "selection"]
    value: Data
    enabled: bool
    icon: str | None
    placement: Literal["header", "composer", "menu"]
    options: list[dict[str, Data]]


class ControlActions(Protocol):
    @request(errors=str)
    def invoke(self, *, value: Data = None) -> None: ...


@protocol(name="kayden.controls", version="1")
class Controls(Protocol):
    controls: Contributions[ControlInfo, ControlActions]


@protocol(name="kayden.output", version="1")
class Output(Protocol):
    @request
    def send(self, *, token: str) -> None: ...
    @request
    def status(self, *, message: str) -> None: ...
    @request
    def interrupt(self) -> None: ...
    @request
    def flush(self) -> None: ...


@protocol(name="kayden.capture", version="1")
class Capture(Protocol):
    @request(errors=str)
    def start_capture(self) -> None: ...
    @request(errors=str)
    def finish_capture(self) -> str: ...
    @request(errors=str)
    def cancel_capture(self) -> None: ...
    @request
    def capture_label(self) -> str: ...
