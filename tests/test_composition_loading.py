from types import SimpleNamespace
from unittest.mock import patch

import pytest

from kayden.runtime.configuration import construct, packages
from kayden.runtime.host import Runtime
from test_composition import Provider


def catalog(**factories):
    return {name: SimpleNamespace(load=lambda factory=factory: factory)
            for name, factory in factories.items()}


def test_passes_options_only_to_selected_factory():
    values = {"modules": [{"id": "weather", "package": "example.weather",
                           "options": {"value": "snow"}}]}
    with patch("kayden.runtime.configuration.packages", return_value=catalog(**{"example.weather": Provider})):
        with Runtime.from_config(values) as host:
            assert host.modules["weather"].value == "snow"


def test_disabled_instances_are_not_constructed():
    def fail():
        raise AssertionError("disabled module was constructed")
    with patch("kayden.runtime.configuration.packages", return_value=catalog(**{"example.off": fail})):
        with Runtime.from_config({"modules": [{"id": "off", "package": "example.off", "enabled": False}]}) as host:
            assert not host.modules


def test_partial_construction_is_cleaned_up():
    first = Provider()
    def fail():
        raise RuntimeError("failed constructor")
    factories = catalog(**{"example.first": lambda: first, "example.fail": fail})
    with patch("kayden.runtime.configuration.packages", return_value=factories):
        with pytest.raises(RuntimeError, match="failed constructor"):
            Runtime.from_config({"modules": [{"id": "one", "package": "example.first"},
                                            {"id": "two", "package": "example.fail"}]})
    assert first.stopped


def test_close_stops_in_reverse_order_and_is_idempotent():
    stopped = []
    class Stoppable:
        def __init__(self, name):
            self.name = name
        def stop(self):
            stopped.append(self.name)
    host = Runtime({"first": Stoppable("first"), "second": Stoppable("second")})
    host.start()
    host.close()
    host.close()
    assert stopped == ["second", "first"]


@pytest.mark.parametrize("value", ["", "  ", "a" * 65, "line\nbreak", 12])
def test_rejects_invalid_assistant_name(value):
    with pytest.raises(ValueError, match="assistant.name"):
        Runtime.from_config({"modules": [], "assistant": {"name": value}})


def test_identity_and_permission_rules_survive_loading():
    values = {"modules": [], "assistant": {"name": "Ahri"},
              "permissions": {"tool.forget_memory": "deny"}}
    with Runtime.from_config(values) as host:
        assert host.settings["assistant_name"] == "Ahri"
        assert host.settings["permissions"] == values["permissions"]


def test_rejects_invalid_permission_rules():
    with pytest.raises(ValueError, match="unsupported permission decision"):
        Runtime.from_config({"modules": [], "permissions": {"tool.write": "sometimes"}})


def test_discovery_does_not_import_optional_providers():
    with patch("kayden.runtime.configuration.importlib.import_module") as load:
        assert "kayden.chatgpt" in packages()
    load.assert_not_called()


def test_discovery_rejects_duplicate_package_ids():
    with patch("kayden.runtime.configuration.entry_points", return_value=[SimpleNamespace(name="kayden.chatgpt")]):
        with pytest.raises(ValueError, match="duplicate module package"):
            packages()


def test_missing_optional_dependency_has_actionable_error():
    error = ModuleNotFoundError("no sounddevice", name="sounddevice")
    with patch("kayden.runtime.configuration.importlib.import_module", side_effect=error):
        with pytest.raises(ModuleNotFoundError, match="sounddevice.*optional dependency"):
            construct("kayden.kokoro")


@pytest.mark.parametrize("value", ["wrong", [None], [{"id": "x", "package": "kayden.clock", "options": "wrong"}]])
def test_rejects_malformed_module_declarations(value):
    with pytest.raises(TypeError):
        Runtime.from_config({"modules": value})


def test_duplicate_instance_ids_include_disabled_instances():
    with pytest.raises(ValueError, match="unique"):
        Runtime.from_config({"modules": [
            {"id": "x", "package": "kayden.clock", "enabled": False},
            {"id": "x", "package": "kayden.calculator", "enabled": False},
        ]})
