from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

from kayden.config import save_composition_selections, tomllib
from kayden.application.host import Runtime
from test_composition import Provider
from test_composition import Consumer
import pytest


def test_explicit_composition_loads_plain_extension_factory():
    entry = SimpleNamespace(load=lambda: Provider)
    values = {"modules": [{"id": "local-weather", "package": "example.weather",
                           "options": {"value": "snow"}}]}
    original = deepcopy(values)
    with patch("kayden.application.configuration.packages", return_value={"example.weather": entry}):
        with Runtime.from_config(values) as runtime:
            assert list(runtime.modules) == ["local-weather"]
            assert runtime.modules["local-weather"].value == "snow"
    assert values == original


def test_category_configuration_is_rejected_with_upgrade_guidance():
    with pytest.raises(ValueError, match=r"requires \[\[modules\]\].*README"):
        Runtime.from_config({"core": "chatgpt", "memory": "continuity"})


def test_mixed_category_and_instance_configuration_is_rejected():
    with pytest.raises(ValueError, match="unsupported configuration keys.*core"):
        Runtime.from_config({"modules": [], "core": "chatgpt"})


def test_category_qualified_package_aliases_are_not_available():
    from kayden.application.configuration import construct, packages
    assert "kayden.core.deepseek" not in packages()
    with pytest.raises(ValueError, match="unknown installed module"):
        construct("kayden.core.deepseek")


def test_frontend_selection_replaces_provider_and_persists_canonical_package(tmp_path):
    from kayden.modules.conversation.frontend import ApplyModuleSelections, ModulesConfigured

    original = Provider("old")
    factories = {
        "example.old": SimpleNamespace(load=lambda: lambda: original),
        "example.new": SimpleNamespace(load=lambda: lambda: Provider("new")),
        "example.client": SimpleNamespace(load=lambda: Consumer),
    }
    path = tmp_path / "config.toml"
    path.write_text('# keep me\n[[modules]]\nid = "service"\npackage = "example.old"\n'
                    '[[modules]]\nid = "client"\npackage = "example.client"\n')
    with patch("kayden.application.configuration.packages", return_value=factories):
        with Runtime.from_config(tomllib.loads(path.read_text())) as host:
            host.manager.path = path
            connection = host._open_connection(lambda command: None)
            events = []
            connection.subscribe(events.append)
            connection.send(ApplyModuleSelections({"service": ["example.new"]}))
            assert original.stopped
            assert host.communication.port("client").call("forecast", "forecast", city="London") == "London: new"
            assert any(isinstance(event, ModulesConfigured) for event in events)
            assert host.manager.records["service"]["package"] == "example.new"
    assert tomllib.loads(path.read_text())["modules"][0]["package"] == "example.new"
    assert path.read_text().startswith("# keep me")


def test_failed_selection_preserves_active_provider_and_record():
    factories = {
        "example.weather": SimpleNamespace(load=lambda: Provider),
        "example.client": SimpleNamespace(load=lambda: Consumer),
        "example.empty": SimpleNamespace(load=lambda: object),
    }
    values = {"modules": [{"id": "service", "package": "example.weather"},
                           {"id": "client", "package": "example.client"}]}
    with patch("kayden.application.configuration.packages", return_value=factories):
        with Runtime.from_config(values) as host:
            original = host.modules["service"]
            with pytest.raises(ValueError, match="requires example.weather"):
                host.manager.apply(host, {"service": ["example.empty"]})
            assert host.modules["service"] is original
            assert host.manager.records["service"]["package"] == "example.weather"
            assert not original.stopped


def test_saving_instance_selection_preserves_options_and_comments(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(
        '# local note\n[[modules]]\nid = "model"\n'
        'package = "kayden.deepseek" # keep this comment\n'
        '[modules.options]\nmodel = "my-model"\n\n'
        '[[modules]]\nid = "speaker"\npackage = "kayden.sherpa_tts"\n\n'
        '[assistant]\nname = "Ahri"\n'
    )
    save_composition_selections({
        "model": {"package": "kayden.openai", "enabled": True},
        "speaker": {"package": "kayden.sherpa_tts", "enabled": False},
    }, path=path)
    parsed = tomllib.loads(path.read_text())
    assert parsed["modules"][0]["package"] == "kayden.openai"
    assert parsed["modules"][0]["options"] == {"model": "my-model"}
    assert parsed["modules"][1]["enabled"] is False
    assert parsed["assistant"]["name"] == "Ahri"
    assert "# local note" in path.read_text()
    assert "# keep this comment" in path.read_text()
