import threading
from typing import Iterator, Protocol

import pytest

from kayden_runtime import (BoundaryError, Cancelled, DataSubscription, DiscoverySubscription,
                            Event, KaydenModule, Offer, Requirement, Task, protocol, request, stream)
from helpers import ControlModule, ControlConsumer
from kayden_runtime.composition import Composition
from kayden.application.host import Runtime


@protocol(name="example.weather", version="1")
class WEATHER(Protocol):
    @request
    def forecast(self, *, city: str) -> str: ...


@protocol(name="example.time", version="1")
class TIME(Protocol):
    @request
    def now(self) -> int: ...


@protocol(name="example.weather_feed", version="1")
class WeatherFeed(Protocol):
    @stream
    def forecast(self, *, city: str) -> Iterator[str]: ...


@protocol(name="example.signals", version="1")
class Signals(Protocol):
    ping: Event[str]


class Provider:
    def __init__(self, value="sunny"):
        self.value = value
        self.stopped = False

    def offers(self):
        return (Offer(WEATHER, {"forecast": lambda city: f"{city}: {self.value}"}),)

    def stop(self):
        self.stopped = True


class Consumer(KaydenModule):
    requirements = {"forecast": Requirement(WEATHER)}


def test_plain_modules_resolve_without_categories_or_inheritance():
    with Runtime({"service": Provider(), "client": Consumer()}) as runtime:
        port = runtime.communication.port("client")
        assert port.call("forecast", "forecast", city="London") == "London: sunny"
        with pytest.raises(PermissionError):
            port.call("undeclared", "forecast", "London")
        with pytest.raises(PermissionError):
            port.call("forecast", "stop")


def test_one_module_can_offer_several_capabilities():
    class Several(Provider):
        def offers(self):
            return (*super().offers(), Offer(TIME, {"now": lambda: 42}))

    class Client(Consumer):
        requirements = {**Consumer.requirements, "clock": Requirement(TIME)}

    with Runtime({"server": Several(), "client": Client()}) as runtime:
        assert runtime.communication.port("client").call("clock", "now") == 42


def test_ambiguity_rejected_and_consumers_can_choose_different_providers():
    modules = {"a": Provider("rain"), "b": Provider("snow"),
               "first": Consumer(), "second": Consumer()}
    composition = Composition()
    with pytest.raises(ValueError, match="first.forecast"):
        composition.stage(modules)
    with Runtime(modules, bindings={"first": {"forecast": "a"},
                                    "second": {"forecast": "b"}}) as runtime:
        assert runtime.communication.port("first").call("forecast", "forecast", city="A") == "A: rain"
        assert runtime.communication.port("second").call("forecast", "forecast", city="B") == "B: snow"


def test_optional_and_many_requirements():
    class Client(KaydenModule):
        requirements = {"optional": Requirement(WEATHER, optional=True),
                        "all": Requirement(WEATHER, many=True)}

    with Runtime({"client": Client()}) as runtime:
        port = runtime.communication.port("client")
        assert not port.available("optional")
        assert port.request_all("all", "forecast", city="London") == {}
    with Runtime({"client": Client(), "b": Provider("snow"), "a": Provider("rain")},
                 bindings={"client": {"optional": "a"}}) as runtime:
        outcomes = runtime.communication.port("client").request_all("all", "forecast", city="London")
        assert list(outcomes) == ["a", "b"]
        assert outcomes["b"].value == "London: snow"
        with pytest.raises(ValueError, match="request_all"):
            runtime.communication.port("client").call("all", "forecast", city="London")


def test_missing_required_and_invalid_optional_binding_rejected():
    composition = Composition()
    with pytest.raises(ValueError, match="example.weather"):
        composition.stage({"client": Consumer()})

    class Optional(KaydenModule):
        requirements = {"weather": Requirement(WEATHER, optional=True)}

    with pytest.raises(ValueError, match="explicit binding"):
        composition.stage({"client": Optional()}, {"client": {"weather": "missing"}})


def test_cycles_resolve_before_activation_without_startup_order():
    @protocol(name="example.first", version="1")
    class first(Protocol):
        @request
        def run(self) -> str: ...
    @protocol(name="example.second", version="1")
    class second(Protocol):
        @request
        def run(self) -> str: ...

    class A(KaydenModule):
        requirements = {"peer": Requirement(second)}

        def offers(self):
            return (Offer(first, {"run": lambda: "A"}),)

    class B(KaydenModule):
        requirements = {"peer": Requirement(first)}

        def offers(self):
            return (Offer(second, {"run": lambda: "B"}),)

    with Runtime({"a": A(), "b": B()}) as runtime:
        assert runtime.communication.port("a").call("peer", "run") == "B"
        assert runtime.communication.port("b").call("peer", "run") == "A"


def test_swap_rebinds_unchanged_consumer_and_invalidates_old_port():
    old, client = Provider(), Consumer()
    with Runtime({"provider": old, "client": client}) as runtime:
        stale = runtime.communication.port("provider")
        port = runtime.communication.port("client")
        runtime.swap({"provider": Provider("cloudy")})
        assert port.call("forecast", "forecast", city="London") == "London: cloudy"
        assert old.stopped
        with pytest.raises(RuntimeError, match="no longer active"):
            stale.publish("example.weather", "unknown", None)


def test_required_provider_removal_preserves_active_composition():
    provider = Provider()
    with Runtime({"provider": provider, "client": Consumer()}) as runtime:
        with pytest.raises(ValueError):
            runtime.swap({"provider": None})
        assert not provider.stopped
        assert runtime.modules["provider"] is provider


def test_stream_holds_swap_boundary_until_closed():
    entered, release = threading.Event(), threading.Event()

    class Streaming(Provider):
        def offers(self):
            def forecast(city):
                entered.set()
                yield city
                assert release.wait(2)
                yield "done"
            return (Offer(WeatherFeed, {"forecast": forecast}),)

    class StreamConsumer(Consumer):
        requirements = {"forecast": Requirement(WeatherFeed)}

    old = Streaming()
    with Runtime({"provider": old, "client": StreamConsumer()}) as runtime:
        stream = runtime.communication.port("client").call("forecast", "forecast", city="London")
        assert next(stream) == "London"
        done = threading.Event()
        errors = []

        def swap():
            try:
                runtime.swap({"provider": Streaming("new")})
                done.set()
            except Exception as error:
                errors.append(error)

        thread = threading.Thread(target=swap)
        thread.start()
        try:
            assert not done.wait(.03)
            assert not old.stopped
            stream.close()
            thread.join(2)
            assert not errors
            assert done.is_set()
        finally:
            release.set()
            stream.close()
            thread.join(2)


def test_dynamic_delivery_and_static_rejection():
    received = []

    class Producer(KaydenModule):
        def offers(self):
            return (Offer(Signals, {}),)

    class Dynamic(KaydenModule):
        communication_mode = "dynamic"
        requirements = {"signals": Requirement(Signals)}

        def subscriptions(self):
            return (DataSubscription("signals", "ping", received.append),)

    class Static(Dynamic):
        communication_mode = "static"

    with pytest.raises(PermissionError, match="static"):
        Composition().stage({"producer": Producer(), "bad": Static()})
    with Runtime({"producer": Producer(), "consumer": Dynamic()}) as runtime:
        runtime.communication.port("producer").publish("example.signals", "ping", "hello")
        runtime.swap({"consumer": None})
        runtime.communication.port("producer").publish("example.signals", "ping", "gone")
    assert [item["payload"] for item in received] == ["hello"]


def test_only_one_main_thread_task_is_allowed():
    class Main(KaydenModule):
        def tasks(self):
            return (Task(lambda: None, main_thread=True),)

    with pytest.raises(ValueError, match="main-thread"):
        Runtime({"first": Main(), "second": Main()}).start()


def test_a_custom_workflow_can_run_without_any_default_assistant_modules():
    calls = []

    class Custom(Consumer):
        def tasks(self):
            return (Task(lambda: calls.append(self._port.call(
                "forecast", "forecast", city="London"
            )), main_thread=True),)

    with Runtime({"my-workflow": Custom(), "weather": Provider()}) as runtime:
        runtime.run()
    assert calls == ["London: sunny"]


def test_many_streams_remain_independent_and_hold_the_boundary():
    class Streaming(Provider):
        def offers(self):
            return (Offer(WeatherFeed, {"forecast": lambda city: iter([city, self.value])}),)

    class Client(KaydenModule):
        requirements = {"all": Requirement(WeatherFeed, many=True)}

    with Runtime({"one": Streaming("rain"), "two": Streaming("sun"), "client": Client()}) as runtime:
        outcomes = runtime.communication.port("client").request_all("all", "forecast", city="London")
        assert list(outcomes["one"].value) == ["London", "rain"]
        assert list(outcomes["two"].value) == ["London", "sun"]
        runtime.swap({"one": Streaming()})


def test_preparation_failure_disposes_only_candidate():
    class Broken(Provider):
        def attach(self, port):
            raise ValueError("preparation failed")

    original, candidate = Provider(), Broken()
    with Runtime({"provider": original, "client": Consumer()}) as runtime:
        with pytest.raises(ValueError, match="preparation failed"):
            runtime.swap({"provider": candidate})
        assert candidate.stopped
        assert not original.stopped
        assert runtime.communication.port("client").call("forecast", "forecast", city="A") == "A: sunny"


def test_declared_attributes_and_versions_must_match():
    class Requires(KaydenModule):
        requirements = {"weather": Requirement(WEATHER, attributes={"units": "metric"})}

    with pytest.raises(ValueError, match="example.weather"):
        Composition().stage({"client": Requires(), "provider": Provider()})

    @protocol(name="example.weather", version="2")
    class NewWeather(Protocol):
        @request
        def forecast(self, *, city: str) -> str: ...
    class NewVersion(KaydenModule):
        requirements = {"weather": Requirement(NewWeather)}

    with pytest.raises(ValueError, match="example.weather"):
        Composition().stage({"client": NewVersion(), "provider": Provider()})


def test_request_policy_is_enforced_at_generic_execution_boundary():
    from kayden_runtime.permissions import OperationDefinition, PermissionDenied
    called = []

    class Protected:
        def offers(self):
            return (Offer(WEATHER, {"forecast": lambda city: called.append(city)},
                          policies={"forecast": OperationDefinition(
                              "weather.forecast", "Forecast", default_decision="deny"
                          )}),)

    with Runtime({"provider": Protected(), "client": Consumer()}) as runtime:
        with pytest.raises(PermissionDenied):
            runtime.communication.port("client").call("forecast", "forecast", city="London")
    assert called == []


def test_contribution_subscriptions_get_initial_and_replacement_snapshots():
    from kayden.modules.conversation.controls import ControlContribution
    snapshots = []

    class Controls(ControlModule):

        def __init__(self, label):
            self.label = label

        def contributions(self):
            return (ControlContribution("example.control", self.label, "button", lambda value: None).registration(),)

    class Watcher(ControlConsumer):
        communication_mode = "dynamic"

        def contribution_subscriptions(self):
            return (DiscoverySubscription("controls", "controls", snapshots.append),)

    with Runtime({"watcher": Watcher(), "first": Controls("first"), "second": Controls("second")}) as runtime:
        assert len(snapshots) == 1
        assert {item["id"] for item in snapshots[0].descriptors} == {
            "first/example.control", "second/example.control"
        }
        assert all("invoke" not in item for item in snapshots[0].descriptors)
        runtime.swap({"first": Controls("new")})
        assert snapshots[-1].revision > snapshots[0].revision
        assert snapshots[-1].descriptors[0]["descriptor"]["label"] == "new"


def test_swapping_restarts_owned_worker_tasks():
    class Worker(KaydenModule):
        def __init__(self):
            self.started = threading.Event()
            self.stop_requested = threading.Event()
            self.finished = threading.Event()

        def tasks(self):
            def run():
                self.started.set()
                self.stop_requested.wait()
                self.finished.set()
            return (Task(run, stop=self.stop_requested.set),)

    old, new = Worker(), Worker()
    with Runtime({"worker": old}) as runtime:
        assert old.started.wait(1)
        runtime.swap({"worker": new})
        assert old.finished.is_set()
        assert new.started.wait(1)
    assert new.finished.is_set()


def test_public_descriptors_cannot_hide_callbacks_in_values():
    from kayden.modules.conversation.controls import ControlContribution

    class Leaky(ControlModule):

        def contributions(self):
            return (ControlContribution(
                "example.leaky", "Leaky", "button", lambda value: None,
                value=lambda: "private callback",
            ).registration(),)

    with pytest.raises(BoundaryError):
        Composition().stage({"bad": Leaky()})


def test_shutdown_cancels_work_before_stopping_its_provider():
    entered, release = threading.Event(), threading.Event()

    class Running(Provider):
        def __init__(self):
            super().__init__()
            self.executing = False

        def offers(self):
            def forecast(city):
                self.executing = True
                entered.set()
                assert release.wait(2)
                self.executing = False
                return city
            return (Offer(WEATHER, {"forecast": forecast}),)

        def cancel(self):
            release.set()

        def stop(self):
            assert not self.executing
            super().stop()

    provider = Running()
    runtime = Runtime({"provider": provider, "client": Consumer()})
    runtime.start()
    result = []
    def work():
        try:
            runtime.communication.port("client").call("forecast", "forecast", city="London")
        except Cancelled:
            result.append("cancelled")
    thread = threading.Thread(target=work)
    thread.start()
    assert entered.wait(1)
    runtime.close()
    thread.join(2)
    assert provider.stopped
    assert result == ["cancelled"]


def test_failed_validation_cleans_prepared_task_resources():
    disposed = threading.Event()

    class Candidate(Provider):
        def tasks(self):
            return (Task(lambda: None, stop=disposed.set),)

        def validate(self, port):
            raise ValueError("invalid candidate")

    old = Provider()
    with Runtime({"provider": old}) as runtime:
        with pytest.raises(ValueError, match="invalid candidate"):
            runtime.swap({"provider": Candidate()})
        assert disposed.is_set()
        assert not old.stopped
