"""Stdlib-only proof, run against source and the isolated Kayden wheel."""
import builtins
import sys
import struct

original_import = builtins.__import__


def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
    caller = (globals or {}).get("__name__", "")
    if name == "kayden" or name.startswith("kayden."):
        raise AssertionError("runtime imported application package: " + name)
    if caller.startswith("protocol_fixtures.") and (name.startswith("protocol_fixtures") or level):
        raise AssertionError("fixture imported a peer application module")
    return original_import(name, globals, locals, fromlist, level)


builtins.__import__ = guarded_import

from kayden_runtime import (Composition, Runtime, describe_module,
                            replacement_compatibility, validate_module_manifest)
from protocol_fixtures import adapter, alternate, consumer, kelvin, provider

first = describe_module("example.sensor", provider.Module())
validate_module_manifest(first, provider.Module())
assert replacement_compatibility(first, first) == "compatible"
assert replacement_compatibility(describe_module("example.monitor", consumer.ReaderModule()),
                                 describe_module("another.monitor", consumer.ReaderModule())) == "unverified"

with Runtime({"sensor": provider.Module(), "monitor": consumer.Module()}) as runtime:
    port = runtime.communication.port("monitor")
    assert port.call("weather", "read") == {"temperature": 20.0}
    stream = port.call("feed", "watch")
    assert len(list(stream)) == 2 and stream.result == 2
    runtime.communication.port("sensor").publish("example.sensor.feed", "changed", {"temperature": 20.0})
    assert runtime.modules["monitor"].events
    address, = port.discover("feed", "actions")
    port.invoke("feed", address, "set_reference", temperature=21.0)
    assert port.call("weather", "read") == {"temperature": 21.0}
    assert port.call("binary", "echo", data=b"pcm") == b"pcm"
    frame = {"samples": struct.pack("<3h", 1, -2, 3), "sample_rate": 16000, "channels": 1}
    returned = port.call("binary", "pcm", frame=frame)
    assert struct.unpack("<3h", returned["samples"]) == (1, -2, 3)
    assert returned is not frame

with Runtime({"sensor": provider.Module(), "monitor": consumer.ReaderModule()}) as runtime:
    port = runtime.communication.port("monitor")
    runtime.swap({"sensor": alternate.Module()})
    assert port.call("weather", "read") == {"temperature": 21.5}

try:
    Composition().stage({"sensor": kelvin.Module(), "monitor": consumer.ReaderModule()})
except ValueError:
    pass
else:
    raise AssertionError("incompatible direct binding was accepted")

with Runtime({"sensor": kelvin.Module(), "translate": adapter.Module(), "monitor": consumer.ReaderModule()},
             bindings={"translate": {"source": "sensor"}, "monitor": {"weather": "translate"}}) as runtime:
    assert runtime.communication.port("monitor").call("weather", "read") == {"temperature": 20.0}

assert not any(name == "kayden" or name.startswith("kayden.") for name in sys.modules)
print("standalone protocol proof passed")
