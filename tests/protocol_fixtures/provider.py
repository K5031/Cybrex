from typing import Generator, Protocol, TypedDict

from kayden_runtime import (
    Contribution, Contributions, Event, KaydenModule, Offer, current_context,
    protocol, request, stream,
)


class Reading(TypedDict):
    temperature: float


class ActionInfo(TypedDict):
    label: str


class Calibration(Protocol):
    @request
    def set_reference(self, *, temperature: float) -> None: ...

    @stream
    def samples(self) -> Generator[float, None, str]: ...


@protocol(name="example.temperature.v1", version="1")
class Temperature(Protocol):
    @request
    def read(self, *, location: str = "office") -> Reading: ...


@protocol(name="example.sensor.feed", version="1")
class Feed(Protocol):
    @stream
    def watch(self, *, count: int = 2) -> Generator[Reading, None, int]: ...

    changed: Event[Reading]
    actions: Contributions[ActionInfo, Calibration]


class PCMFrame(TypedDict):
    samples: bytes
    sample_rate: int
    channels: int


@protocol(name="example.binary", version="1")
class Binary(Protocol):
    @request
    def echo(self, *, data: bytes) -> bytes: ...

    @request
    def pcm(self, *, frame: PCMFrame) -> PCMFrame: ...


class Module(KaydenModule):
    def __init__(self, temperature=20.0):
        self.temperature = temperature
        self.stream_closed = False
        self.stopped = False
        self.context = None

    def offers(self):
        return (Offer(Temperature, {"read": self.read}),
                Offer(Feed, {"watch": self.watch}),
                Offer(Binary, {"echo": lambda data: data, "pcm": lambda frame: frame}))

    def read(self, *, location):
        self.context = current_context()
        return {"temperature": self.temperature}

    def watch(self, *, count):
        try:
            for _ in range(count):
                current_context().cancellation.check()
                yield {"temperature": self.temperature}
            return count
        finally:
            self.stream_closed = True

    def contributions(self):
        def set_reference(*, temperature):
            self.temperature = temperature

        def samples():
            yield self.temperature
            return "done"
        return (Contribution(Feed, "actions", "sensor.calibrate", {"label": "Calibrate"},
                             {"set_reference": set_reference, "samples": samples}),)

    def stop(self):
        self.stopped = True
