import subprocess
import logging
import sys
import threading
from pathlib import Path
from typing import Protocol, TypedDict

import pytest

from kayden_runtime import (
    ApplicationError, BoundaryError, Cancelled, CancellationToken, Composition,
    KaydenModule, Limits,
    Offer, ProviderError, Requirement, Runtime, current_context, protocol, request,
)
from kayden_runtime.permissions import InvocationContext, OperationDefinition, PermissionDenied
from protocol_fixtures import adapter, alternate, consumer, kelvin, provider


def test_independent_requests_defaults_provider_replacement_and_stale_ports():
    old = provider.Module()
    with Runtime({"sensor": old, "monitor": consumer.ReaderModule()}) as runtime:
        port = runtime.communication.port("monitor")
        stale = runtime.communication.port("sensor")
        assert port.call("weather", "read") == {"temperature": 20.0}
        assert (old.context.requester, old.context.provider) == ("monitor", "sensor")
        runtime.swap({"sensor": alternate.Module()})
        assert port.call("weather", "read", location="office") == {"temperature": 21.5}
        assert old.stopped
        with pytest.raises(RuntimeError, match="no longer active"):
            stale.publish("example.sensor.feed", "changed", {"temperature": 99.0})


def test_explicit_ordinary_adapter_and_incompatible_direct_binding():
    with pytest.raises(ValueError, match="example.temperature.v1"):
        Composition().stage({"sensor": kelvin.Module(), "monitor": consumer.ReaderModule()})
    modules = {"sensor": kelvin.Module(), "translate": adapter.Module(),
               "monitor": consumer.ReaderModule()}
    bindings = {"translate": {"source": "sensor"}, "monitor": {"weather": "translate"}}
    with Runtime(modules, bindings=bindings) as runtime:
        assert runtime.communication.port("monitor").call("weather", "read") == {"temperature": 20.0}


def test_adapter_does_not_bypass_or_hide_downstream_permission_denial():
    class Protected(kelvin.Module):
        def offers(self):
            return (Offer(kelvin.SensorProtocol, {"read": lambda location: pytest.fail("denied")},
                          policies={"read": OperationDefinition("sensor.read", "Read", default_decision="deny")}),)

    with Runtime({"sensor": Protected(), "translate": adapter.Module(), "monitor": consumer.ReaderModule()},
                 bindings={"translate": {"source": "sensor"}, "monitor": {"weather": "translate"}}) as runtime:
        with pytest.raises(PermissionDenied):
            runtime.communication.port("monitor").call("weather", "read")


@pytest.mark.parametrize("version,extra", [("2", False), ("1", True)])
def test_name_uniqueness_rejects_versions_and_partial_definitions_even_if_unbound(version, extra):
    @protocol(name="example.temperature.v1", version=version)
    class Conflict(Protocol):
        @request
        def read(self, *, location: str = "office") -> provider.Reading: ...

    if extra:
        @request
        def extra_method(self) -> None: ...
        Conflict.extra_method = extra_method

    class Unused(KaydenModule):
        requirements = {"optional": Requirement(Conflict, optional=True)}

    with pytest.raises(ValueError, match="inconsistent.*example.temperature.v1"):
        Composition().stage({"sensor": provider.Module(), "unused": Unused()})


def test_failed_swap_preserves_provider_and_active_definition():
    sensor = provider.Module()
    with Runtime({"sensor": sensor, "monitor": consumer.ReaderModule()}) as runtime:
        with pytest.raises(ValueError):
            runtime.swap({"sensor": kelvin.Module()})
        assert runtime.modules["sensor"] is sensor
        assert not sensor.stopped
        assert runtime.communication.port("monitor").call("weather", "read")["temperature"] == 20.0


def test_input_output_and_operation_visibility_validation():
    sensor = provider.Module()
    with Runtime({"sensor": sensor, "monitor": consumer.ReaderModule()}) as runtime:
        port = runtime.communication.port("monitor")
        for args, kwargs in ((("office",), {}), ((), {"location": 4}), ((), {"unknown": "x"})):
            with pytest.raises(BoundaryError):
                port.call("weather", "read", *args, **kwargs)
        with pytest.raises(PermissionError):
            port.call("weather", "private")
        with pytest.raises(PermissionError):
            port.call("not_declared", "read")
        sensor.temperature = 20  # int is not silently converted to float
        with pytest.raises(BoundaryError, match="float"):
            port.call("weather", "read")
        assert runtime.communication._active == 0
        assert not runtime.communication._active_tokens


def test_default_arguments_are_authorized_exactly_and_policies_cannot_mutate_them():
    seen, executed = [], []

    def policy(args, kwargs):
        seen.append(dict(kwargs))
        kwargs["location"] = "do not execute this"
        return OperationDefinition("sensor.read", "Read")

    class Protected(KaydenModule):
        def offers(self):
            def read(**kwargs):
                executed.append(kwargs)
                return {"temperature": 20.0}
            return (Offer(provider.Temperature, {"read": read}, policies={"read": policy}),)

    with Runtime({"sensor": Protected(), "monitor": consumer.ReaderModule()}) as runtime:
        runtime.communication.port("monitor").call("weather", "read")
    assert seen == executed == [{"location": "office"}]

    with Runtime({"sensor": Protected(), "monitor": consumer.ReaderModule()},
                 settings={"permissions": {"sensor.read": "deny"}}) as runtime:
        with pytest.raises(PermissionDenied):
            runtime.communication.port("monitor").call("weather", "read")
    assert len(executed) == 1


def test_events_contribution_snapshots_permissions_and_stale_addresses():
    monitor = consumer.Module()
    with Runtime({"sensor": provider.Module(), "monitor": monitor}) as runtime:
        source = runtime.communication.port("sensor")
        port = runtime.communication.port("monitor")
        assert len(monitor.snapshots) == 1
        source.publish("example.sensor.feed", "changed", {"temperature": 20.0})
        assert monitor.events[0]["source"] == "sensor"
        assert monitor.events[0]["payload"] == {"temperature": 20.0}
        with pytest.raises(BoundaryError):
            source.publish("example.sensor.feed", "changed", {"temperature": "bad"})
        with pytest.raises(PermissionError):
            port.publish("example.sensor.feed", "changed", {"temperature": 1.0})
        with pytest.raises(PermissionError):
            source.publish("example.sensor.feed", "undeclared", None)

        address, = port.discover("feed", "actions")
        assert address["descriptor"] == {"label": "Calibrate"}
        assert "handlers" not in address
        port.invoke("feed", address, "set_reference", temperature=22.0)
        assert port.call("weather", "read")["temperature"] == 22.0
        result = port.invoke("feed", address, "samples")
        assert list(result) == [22.0]
        assert result.result == "done"
        with pytest.raises(PermissionError):
            port.discover("weather", "actions")
        with pytest.raises(BoundaryError):
            port.invoke("feed", address, "set_reference", temperature="bad")
        old_revision = monitor.snapshots[-1].revision
        runtime.swap({"sensor": provider.Module(25.0)})
        assert monitor.snapshots[-1].revision > old_revision
        with pytest.raises(PermissionError, match="stale"):
            port.invoke("feed", address, "set_reference", temperature=1.0)
        fresh, = port.discover("feed", "actions")
        port.invoke("feed", fresh, "set_reference", temperature=26.0)
        assert port.call("weather", "read")["temperature"] == 26.0


def test_contributed_policy_uses_the_same_broker_and_denial_prevents_execution():
    from kayden_runtime import Contribution

    class Protected(provider.Module):
        def contributions(self):
            return (Contribution(provider.Feed, "actions", "sensor.calibrate", {"label": "Protected"},
                                 {"set_reference": lambda temperature: pytest.fail("denied execution"),
                                  "samples": lambda: iter(())},
                                 {"set_reference": OperationDefinition("sensor.calibrate", "Calibrate", default_decision="deny")}),)

    with Runtime({"sensor": Protected(), "monitor": consumer.Module()}) as runtime:
        port = runtime.communication.port("monitor")
        address, = port.discover("feed", "actions")
        with pytest.raises(PermissionDenied):
            port.invoke("feed", address, "set_reference", temperature=20.0)


def test_static_subscriptions_and_duplicate_contribution_ids_reject():
    class Static(consumer.Module):
        communication_mode = "static"

    class Duplicated(provider.Module):
        def contributions(self):
            return super().contributions() * 2

    with pytest.raises(PermissionError, match="static"):
        Composition().stage({"sensor": provider.Module(), "monitor": Static()})
    with pytest.raises(ValueError, match="duplicate"):
        Composition().stage({"sensor": Duplicated()})


def test_stream_results_validation_close_and_scope_cleanup():
    sensor = provider.Module()
    with Runtime({"sensor": sensor, "monitor": consumer.Module()}) as runtime:
        port = runtime.communication.port("monitor")
        result = port.call("feed", "watch", count=2)
        with pytest.raises(RuntimeError, match="terminal"):
            _ = result.result
        assert list(result) == [{"temperature": 20.0}] * 2
        assert result.result == 2
        assert sensor.stream_closed
        result = port.call("feed", "watch")
        assert next(result)["temperature"] == 20.0
        result.close()
        with pytest.raises(RuntimeError, match="terminal"):
            _ = result.result
        sensor.temperature = "invalid"
        with pytest.raises(BoundaryError):
            next(port.call("feed", "watch"))
        assert runtime.communication._active == 0
        assert not runtime.communication._active_tokens


def test_stream_cancellation_and_cross_thread_signal():
    with Runtime({"sensor": provider.Module(), "monitor": consumer.Module()}) as runtime:
        port = runtime.communication.port("monitor")
        token = CancellationToken()
        result = port.cancellable(token).call("feed", "watch")
        assert next(result)
        worker = threading.Thread(target=token.cancel)
        worker.start()
        worker.join(1)
        with pytest.raises(Cancelled):
            next(result)
        assert runtime.communication._active == 0


def test_blocked_cooperative_call_and_nested_adapter_share_cancellation():
    entered = threading.Event()

    class Blocked(KaydenModule):
        def offers(self):
            def read(*, location):
                entered.set()
                assert current_context().cancellation.wait(2)
                current_context().cancellation.check()
                return {"temperature": 293.15}
            return (Offer(kelvin.SensorProtocol, {"read": read}),)

    errors = []
    token = CancellationToken()
    with Runtime({"sensor": Blocked(), "translate": adapter.Module(), "monitor": consumer.ReaderModule()},
                 bindings={"translate": {"source": "sensor"}, "monitor": {"weather": "translate"}}) as runtime:
        port = runtime.communication.port("monitor").cancellable(token)

        def invoke():
            try:
                port.call("weather", "read")
            except BaseException as error:
                errors.append(error)

        thread = threading.Thread(target=invoke)
        thread.start()
        assert entered.wait(1)
        token.cancel()
        thread.join(2)
        assert not thread.is_alive()
        assert len(errors) == 1 and isinstance(errors[0], Cancelled)
        assert runtime.communication._active == 0


def test_stream_holds_swap_scope_and_timeout_preserves_active_provider():
    sensor = provider.Module()
    with Runtime({"sensor": sensor, "monitor": consumer.Module()}) as runtime:
        result = runtime.communication.port("monitor").call("feed", "watch")
        assert next(result)
        with pytest.raises(RuntimeError, match="inside an active"):
            runtime.swap({"sensor": provider.Module()})
        errors = []

        def swap():
            try:
                runtime.swap({"sensor": provider.Module()}, timeout=.02)
            except Exception as error:
                errors.append(error)

        worker = threading.Thread(target=swap)
        worker.start()
        worker.join(1)
        assert isinstance(errors[0], TimeoutError)
        assert runtime.modules["sensor"] is sensor and not sensor.stopped
        result.close()
        runtime.swap({"sensor": provider.Module()})


def test_binary_limits_and_unsupported_objects_do_not_run_user_copy_hooks():
    with Runtime({"sensor": provider.Module(), "monitor": consumer.Module()}) as runtime:
        port = runtime.communication.port("monitor")
        assert port.call("binary", "echo", data=b"\x00\x01") == b"\x00\x01"

        class Hidden:
            def __deepcopy__(self, memo):
                pytest.fail("payload copy hook executed before validation")

        for value in (Hidden(), bytearray(b"not immutable")):
            with pytest.raises(BoundaryError):
                port.call("binary", "echo", data=value)
        runtime.communication.limits = Limits(bytes=2)
        with pytest.raises(BoundaryError, match="limit"):
            port.call("binary", "echo", data=b"too large")


def test_application_errors_and_provider_exceptions_are_not_application_object_transport(caplog):
    class ErrorData(TypedDict):
        message: str

    @protocol(name="example.errors", version="1")
    class Errors(Protocol):
        @request(errors=ErrorData)
        def run(self) -> None: ...

    class Client(KaydenModule):
        requirements = {"errors": Requirement(Errors)}

    class Server(KaydenModule):
        def __init__(self):
            self.error = ApplicationError({"message": "business error"})

        def offers(self):
            def run():
                raise self.error
            return (Offer(Errors, {"run": run}),)

    server = Server()
    with Runtime({"server": server, "client": Client()}) as runtime:
        port = runtime.communication.port("client")
        with pytest.raises(ApplicationError) as error:
            port.call("errors", "run")
        assert error.value.payload == {"message": "business error"}
        assert error.value is not server.error
        server.error = KeyError("implementation-specific")
        with caplog.at_level(logging.ERROR, logger="kayden_runtime.composition"):
            with pytest.raises(ProviderError, match="provider failed"):
                port.call("errors", "run")
        failure = caplog.records[-1]
        assert "requester=client provider=server protocol=example.errors operation=run" in failure.message
        assert failure.exc_info[0] is KeyError
        server.error = ApplicationError({"message": 4})
        with pytest.raises(BoundaryError):
            port.call("errors", "run")


def test_neutral_runtime_and_fixtures_run_without_application_imports():
    runtime_path = Path(__file__).resolve().parents[1] / "src"
    if not runtime_path.exists():
        import kayden_runtime
        runtime_path = Path(kayden_runtime.__file__).resolve().parent.parent
    fixture_path = Path(__file__).resolve().parent
    script = f"import sys; sys.path[:0] = {[str(runtime_path), str(fixture_path)]!r}\n" + (
        fixture_path / "protocol_fixtures/proof.py").read_text()
    result = subprocess.run([sys.executable, "-I", "-S", "-c", script],
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    assert "standalone protocol proof passed" in result.stdout


def test_many_protocol_providers_keep_order_and_per_provider_errors():
    class Many(KaydenModule):
        requirements = {"all": Requirement(consumer.Reader, many=True)}

    bad = provider.Module("wrong type")
    with Runtime({"z": bad, "a": alternate.Module(), "monitor": Many()}) as runtime:
        results = runtime.communication.port("monitor").request_all("all", "read")
        assert list(results) == ["a", "z"]
        assert results["a"].value == {"temperature": 21.5}
        assert isinstance(results["z"].error, BoundaryError)
        assert runtime.communication._active == 0


def test_allowlist_restricts_access_without_partial_definition():
    class Restricted(KaydenModule):
        requirements = {"weather": Requirement(consumer.Reader, operations=())}

    with Runtime({"sensor": provider.Module(), "monitor": Restricted()}) as runtime:
        with pytest.raises(PermissionError, match="restricted"):
            runtime.communication.port("monitor").call("weather", "read")


def test_missing_handlers_and_optional_explicit_binding_fail():
    with pytest.raises(ValueError, match="incomplete handlers"):
        Offer(consumer.Reader, {})

    class Optional(KaydenModule):
        requirements = {"weather": Requirement(consumer.Reader, optional=True)}

    with pytest.raises(ValueError, match="explicit binding"):
        Composition().stage({"monitor": Optional()}, {"monitor": {"weather": "missing"}})


def test_stream_terminal_validation_cross_thread_consume_and_cleanup_failure(caplog):
    class Broken(provider.Module):
        def watch(self, *, count):
            yield {"temperature": 20.0}
            return "not the declared int"

    with Runtime({"sensor": Broken(), "monitor": consumer.Module()}) as runtime:
        result = runtime.communication.port("monitor").call("feed", "watch")
        failures = []

        def wrong_thread():
            try:
                next(result)
            except Exception as error:
                failures.append(error)

        thread = threading.Thread(target=wrong_thread)
        thread.start()
        thread.join(1)
        assert isinstance(failures[0], RuntimeError)
        assert next(result) == {"temperature": 20.0}
        with pytest.raises(BoundaryError, match="stream.result"):
            next(result)
        assert runtime.communication._active == 0

    class BadClose(provider.Module):
        def watch(self, *, count):
            try:
                yield {"temperature": 20.0}
            finally:
                raise KeyError("private cleanup failure")

    with Runtime({"sensor": BadClose(), "monitor": consumer.Module()}) as runtime:
        result = runtime.communication.port("monitor").call("feed", "watch")
        next(result)
        with caplog.at_level(logging.ERROR, logger="kayden_runtime.protocols"):
            with pytest.raises(ProviderError, match="cleanup"):
                result.close()
        failure = caplog.records[-1]
        assert "provider=sensor operation=watch" in failure.message
        assert failure.exc_info[0] is KeyError
        assert runtime.communication._active == 0
        assert not runtime.communication._active_tokens


def test_neutral_headless_approval_and_cancellation_context():
    received = []

    class Protected(provider.Module):
        def offers(self):
            return (Offer(provider.Temperature, {"read": self.read},
                          policies={"read": OperationDefinition("sensor.read", "Read", default_decision="ask")}),)

        def contributions(self):
            return ()

    def approve(request):
        received.append(request)
        assert current_context().cancellation.cancelled() is False
        return True

    with Runtime({"sensor": Protected(), "monitor": consumer.ReaderModule()}, ask=approve) as runtime:
        assert runtime.communication.port("monitor").call("weather", "read")
    assert received[0].context == InvocationContext("system")
    assert received[0].arguments == {"args": (), "kwargs": {"location": "office"}}


def test_shutdown_cancels_cooperative_calls_without_closing_live_resources():
    entered = threading.Event()
    failures = []

    class Blocking(provider.Module):
        def read(self, *, location):
            entered.set()
            current_context().cancellation.wait(2)
            current_context().cancellation.check()
            return {"temperature": 20.0}

    runtime = Runtime({"sensor": Blocking(), "monitor": consumer.ReaderModule()})
    runtime.start()

    def run():
        try:
            runtime.communication.port("monitor").call("weather", "read")
        except Exception as error:
            failures.append(error)

    thread = threading.Thread(target=run)
    thread.start()
    assert entered.wait(1)
    runtime.close()
    thread.join(1)
    assert failures and isinstance(failures[0], Cancelled)
    assert runtime.modules["sensor"].stopped


def test_preparation_ports_cannot_invoke_existing_or_many_routes():
    class Watching(consumer.ReaderModule):
        def validate(self, port):
            for action in (lambda: port.call("weather", "read"),
                           lambda: port.request_all("weather", "read"),
                           lambda: port.publish("example.temperature.v1", "changed", None)):
                with pytest.raises(RuntimeError, match="preparation"):
                    action()

    with Runtime({"sensor": provider.Module(), "monitor": Watching()}) as runtime:
        runtime.swap({"sensor": alternate.Module()})
