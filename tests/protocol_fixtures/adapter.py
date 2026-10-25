from typing import Protocol, TypedDict

from kayden_runtime import KaydenModule, Offer, Requirement, protocol, request


class Value(TypedDict):
    temperature: float


@protocol(name="example.temperature.v1", version="1")
class Celsius(Protocol):
    @request
    def read(self, *, location: str = "office") -> Value: ...


@protocol(name="example.temperature.v2", version="2")
class Kelvin(Protocol):
    @request
    def read(self, *, location: str = "office") -> Value: ...


class Module(KaydenModule):
    requirements = {"source": Requirement(Kelvin)}

    def offers(self):
        return (Offer(Celsius, {"read": self.read}),)

    def read(self, *, location):
        result = self._port.call("source", "read", location=location)
        return {"temperature": result["temperature"] - 273.15}
