"""Another provider implementation with no import of the original provider."""
from typing import Protocol, TypedDict

from kayden_runtime import KaydenModule, Offer, protocol, request


class Result(TypedDict):
    temperature: float


@protocol(name="example.temperature.v1", version="1")
class OtherDeclaration(Protocol):
    """Prose and local class names are not operational."""

    @request
    def read(self, *, location: str = "office") -> Result: ...


class Module(KaydenModule):
    def offers(self):
        return (Offer(OtherDeclaration, {"read": lambda location: {"temperature": 21.5}}),)
