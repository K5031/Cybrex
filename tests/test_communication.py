"""Scoped data communication, never nominal application request classes."""
import threading
from typing import Protocol
import pytest
from kayden_runtime import DataSubscription, Event, Offer, Requirement, Runtime, protocol, request
from helpers import ControlModule, ControlConsumer
from kayden.modules.conversation.controls import ControlContribution


@protocol(name="example.echo", version="1")
class Echo(Protocol):
    ping: Event[str]
    @request
    def echo(self, *, text: str) -> str: ...


class EchoProvider:
    def offers(self):
        return (Offer(Echo, {"echo": lambda text: text}),)


class EchoCaller:
    requirements = {"echo": Requirement(Echo)}


def test_routes_declared_request_without_exposing_provider():
    with Runtime({"caller": EchoCaller(), "provider": EchoProvider()}) as host:
        assert host.communication.port("caller").call("echo", "echo", text="hello") == "hello"


def test_denies_request_not_declared_by_caller():
    with Runtime({"caller": object(), "provider": EchoProvider()}) as host:
        with pytest.raises(PermissionError, match="did not require"):
            host.communication.port("caller").call("echo", "echo", text="hello")


def test_rejects_incomplete_capability_offer():
    with pytest.raises(ValueError, match="incomplete handlers"):
        Offer(Echo, {})


def test_old_port_is_invalid_after_owner_is_replaced():
    with Runtime({"caller": EchoCaller(), "provider": EchoProvider()}) as host:
        old_port = host.communication.port("caller")
        host.swap({"caller": EchoCaller()})
        with pytest.raises(RuntimeError, match="no longer active"):
            old_port.call("echo", "echo", text="stale")


def test_restaging_same_module_keeps_existing_port_valid():
    with Runtime({"caller": EchoCaller(), "provider": EchoProvider()}) as host:
        port = host.communication.port("caller")
        host.swap({})
        assert port.call("echo", "echo", text="still active") == "still active"


class ControlProvider(ControlModule):
    def contributions(self):
        return [ControlContribution("test.provider.toggle", "Toggle", "toggle",
                                    lambda value: None, value=False).registration()]


def test_static_module_can_provide_a_contribution():
    with Runtime({"provider": ControlProvider(), "consumer": ControlConsumer()}) as host:
        controls = host.communication.port("consumer").discover("controls", "controls")
        assert [control["id"] for control in controls] == ["provider/test.provider.toggle"]


def test_static_module_cannot_subscribe_to_events():
    class Consumer(EchoCaller):
        def subscriptions(self):
            return [DataSubscription("echo", "ping", lambda event: None)]
    with pytest.raises(PermissionError, match="static modules"):
        with Runtime({"provider": EchoProvider(), "consumer": Consumer()}):
            pass


def test_dynamic_module_receives_only_declared_events():
    received = []
    class Consumer(EchoCaller):
        communication_mode = "dynamic"
        def subscriptions(self):
            return [DataSubscription("echo", "ping", received.append)]
    with Runtime({"producer": EchoProvider(), "consumer": Consumer()}) as host:
        port = host.communication.port("producer")
        port.publish("example.echo", "ping", "hello")
        with pytest.raises(PermissionError):
            port.publish("example.echo", "undeclared", "bad")
    assert [event["payload"] for event in received] == ["hello"]


def test_swap_waits_for_event_callback():
    entered, release, swapped = threading.Event(), threading.Event(), threading.Event()
    class Consumer(EchoCaller):
        communication_mode = "dynamic"
        def subscriptions(self):
            def receive(event):
                entered.set()
                assert release.wait(2)
            return [DataSubscription("echo", "ping", receive)]
    with Runtime({"producer": EchoProvider(), "consumer": Consumer()}) as host:
        emitter = threading.Thread(target=lambda: host.communication.port("producer").publish("example.echo", "ping", "wait"))
        def replace():
            host.swap({"consumer": None})
            swapped.set()
        replacer = threading.Thread(target=replace)
        try:
            emitter.start()
            assert entered.wait(1)
            replacer.start()
            assert not swapped.wait(.05)
            release.set()
            emitter.join(2)
            replacer.join(2)
            assert swapped.is_set()
        finally:
            release.set()
            emitter.join(2)
            if replacer.ident:
                replacer.join(2)


def test_module_reads_only_descriptors_of_declared_contribution_types():
    with Runtime({"provider": ControlProvider(), "consumer": ControlConsumer(), "other": object()}) as host:
        descriptors = host.communication.port("consumer").discover("controls", "controls")
        assert descriptors[0]["id"] == "provider/test.provider.toggle"
        assert "invoke" not in descriptors[0]
        with pytest.raises(PermissionError):
            host.communication.port("other").discover("controls", "controls")
