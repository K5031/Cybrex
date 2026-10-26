"""A request provider; run this file as a module for a standalone round trip."""

from typing import Protocol

from kayden_runtime import Offer, Requirement, Runtime, protocol, request


@protocol(name="starter.greeting", version="1")
class Greeting(Protocol):
    @request
    def greet(self, *, name: str) -> str: ...


class Module:
    def offers(self):
        return (Offer(Greeting, {"greet": self.greet}),)

    def greet(self, *, name: str) -> str:
        return f"Hello, {name}."


def main():
    class Caller:
        requirements = {"greeting": Requirement(Greeting)}

    with Runtime({"provider": Module(), "caller": Caller()}) as runtime:
        print(runtime.communication.port("caller").call("greeting", "greet", name="Ada"))


if __name__ == "__main__":
    main()
