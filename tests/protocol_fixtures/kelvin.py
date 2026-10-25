from typing import Protocol, TypedDict

from kayden_runtime import KaydenModule, Offer, protocol, request


class Measurement(TypedDict):
    temperature: float


@protocol(name="example.temperature.v2", version="2")
class SensorProtocol(Protocol):
    @request
    def read(self, *, location: str = "office") -> Measurement: ...


class Module(KaydenModule):
    def offers(self):
        return (Offer(SensorProtocol, {"read": lambda location: {"temperature": 293.15}}),)
