from typing import Generator, Protocol, TypedDict

from kayden_runtime import (
    Contributions, DataSubscription, DiscoverySubscription, Event, KaydenModule,
    Requirement, protocol, request, stream,
)


class LocalReading(TypedDict):
    temperature: float


class LocalActionInfo(TypedDict):
    label: str


class LocalCalibration(Protocol):
    @stream
    def samples(self) -> Generator[float, None, str]: ...

    @request
    def set_reference(self, *, temperature: float) -> None: ...


@protocol(name="example.temperature.v1", version="1", description="Consumer's own documentation")
class Reader(Protocol):
    @request
    def read(self, *, location: str = "office") -> LocalReading: ...


@protocol(name="example.sensor.feed", version="1")
class LocalFeed(Protocol):
    actions: Contributions[LocalActionInfo, LocalCalibration]
    changed: Event[LocalReading]

    @stream
    def watch(self, *, count: int = 2) -> Generator[LocalReading, None, int]: ...


class LocalPCMFrame(TypedDict):
    channels: int
    samples: bytes
    sample_rate: int


@protocol(name="example.binary", version="1")
class LocalBinary(Protocol):
    @request
    def echo(self, *, data: bytes) -> bytes: ...

    @request
    def pcm(self, *, frame: LocalPCMFrame) -> LocalPCMFrame: ...


class Module(KaydenModule):
    communication_mode = "dynamic"
    requirements = {"weather": Requirement(Reader), "feed": Requirement(LocalFeed),
                    "binary": Requirement(LocalBinary)}

    def __init__(self):
        self.events = []
        self.snapshots = []

    def subscriptions(self):
        return (DataSubscription("feed", "changed", self.events.append),)

    def contribution_subscriptions(self):
        return (DiscoverySubscription("feed", "actions", self.snapshots.append),)


class ReaderModule(KaydenModule):
    requirements = {"weather": Requirement(Reader)}
