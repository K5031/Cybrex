from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from kayden.config import module_instance_id, save_composition_selections, tomllib
from kayden.support.control_registration import ControlContribution
from kayden.application.host import Runtime
from test_composition import Consumer, Provider


def factories():
    return {
        "example.weather": SimpleNamespace(load=lambda: Provider),
        "example.other-weather": SimpleNamespace(load=lambda: lambda: Provider("snow")),
        "example.client": SimpleNamespace(load=lambda: Consumer),
    }


def test_omitted_id_uses_exact_package_name_without_mutating_input():
    values = {"modules": [{"package": "example.weather"}]}
    original = deepcopy(values)
    with patch("kayden.application.configuration.packages", return_value=factories()):
        with Runtime.from_config(values) as host:
            assert list(host.modules) == ["example.weather"]
            assert host.manager.records["example.weather"]["id"] == "example.weather"
            assert host.manager.catalog(host)[0]["id"] == "example.weather"
    assert values == original


def test_explicit_ids_support_multiple_instances_of_one_package():
    values = {"modules": [
        {"id": "fast", "package": "example.weather", "options": {"value": "sun"}},
        {"id": "smart", "package": "example.weather", "options": {"value": "snow"}},
        {"package": "example.client"},
    ], "bindings": {"example.client": {"forecast": "smart"}}}
    with patch("kayden.application.configuration.packages", return_value=factories()):
        with Runtime.from_config(values) as host:
            assert host.communication.port("example.client").call("forecast", "forecast", city="London") == "London: snow"
            assert set(host.modules) == {"fast", "smart", "example.client"}


@pytest.mark.parametrize("entries", [
    [{"package": "example.weather"}, {"package": "example.weather"}],
    [{"package": "example.weather", "enabled": False}, {"package": "example.weather"}],
    [{"package": "example.weather"}, {"id": "example.weather", "package": "example.client"}],
])
def test_effective_id_collisions_fail_before_constructing_any_module(entries):
    with patch("kayden.application.configuration.construct") as construct:
        with pytest.raises(ValueError, match="unique.*explicit IDs"):
            Runtime.from_config({"modules": entries})
    construct.assert_not_called()


@pytest.mark.parametrize("invalid", ["", " ", None, False, 12, []])
def test_invalid_explicit_ids_do_not_fall_back_to_package(invalid):
    with pytest.raises(ValueError, match="instance IDs must be non-empty"):
        Runtime.from_config({"modules": [{"id": invalid, "package": "example.weather"}]})


def test_derived_ids_are_independent_of_order_and_stable_across_restarts():
    entries = [{"package": "example.weather"}, {"package": "example.client"}]
    with patch("kayden.application.configuration.packages", return_value=factories()):
        for order in (entries, list(reversed(entries))):
            with Runtime.from_config({"modules": order}) as host:
                assert set(host.modules) == {"example.weather", "example.client"}
                assert host.communication.port("example.client").call("forecast", "forecast", city="London") == "London: sunny"


def test_disabling_implicit_instance_preserves_short_form_comments_and_options(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('# local note\n[[modules]]\npackage = "example.weather" # keep\n'
                    '[modules.options]\nvalue = "rain"\n')
    path.chmod(0o600)
    save_composition_selections({"example.weather": {
        "package": "example.weather", "enabled": False,
    }}, path=path)
    text = path.read_text()
    entry = tomllib.loads(text)["modules"][0]
    assert "id" not in entry
    assert module_instance_id(entry) == "example.weather"
    assert not entry["enabled"]
    assert entry["options"] == {"value": "rain"}
    assert "# local note" in text and "# keep" in text
    assert path.stat().st_mode & 0o777 == 0o600


def test_package_switch_pins_identity_and_preserves_bindings_after_restart(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[[modules]]\npackage = "example.weather"\n'
                    '[[modules]]\npackage = "example.client"\n'
                    '[bindings."example.client"]\nforecast = "example.weather"\n')
    with patch("kayden.application.configuration.packages", return_value=factories()):
        with Runtime.from_config(tomllib.loads(path.read_text())) as host:
            host.manager.path = path
            host.manager.apply(host, {"example.weather": ["example.other-weather"]})
            assert host.manager.catalog(host)[0]["id"] == "example.weather"
            assert host.communication.port("example.client").call("forecast", "forecast", city="London") == "London: snow"
        saved = tomllib.loads(path.read_text())
        assert saved["modules"][0]["id"] == "example.weather"
        assert saved["modules"][0]["package"] == "example.other-weather"
        assert "id" not in saved["modules"][1]
        with Runtime.from_config(saved) as restarted:
            assert set(restarted.modules) == {"example.weather", "example.client"}
            assert restarted.communication.port("example.client").call("forecast", "forecast", city="London") == "London: snow"


def test_ui_switch_does_not_reuse_options_from_another_package():
    values = {"modules": [
        {"id": "forecast", "package": "example.weather", "options": {"value": "rain"}},
        {"package": "example.client"},
    ]}
    with patch("kayden.application.configuration.packages", return_value=factories()):
        with Runtime.from_config(values) as host:
            choices = host.manager.catalog(host)[0]["options"]
            # These test packages have no discovery manifests: keep only the
            # configured choice, while explicit Apply still validates a swap.
            assert {option["id"] for option in choices} == {"example.weather"}
            assert host.manager.catalog(host)[0]["selected"] == ["example.weather"]
            with pytest.raises(ValueError, match="package-specific options"):
                host.manager.apply(host, {"forecast": ["example.other-weather"]})
            assert host.modules["forecast"].value == "rain"
            assert host.manager.records["forecast"]["package"] == "example.weather"


def test_package_switch_cannot_collide_with_another_implicit_instance(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[[modules]]\npackage = "example.weather"\n'
                    '[[modules]]\npackage = "example.other-weather"\n')
    save_composition_selections({"example.weather": {"package": "example.other-weather"}}, path=path)
    entries = tomllib.loads(path.read_text())["modules"]
    assert [module_instance_id(entry) for entry in entries] == ["example.weather", "example.other-weather"]
    assert entries[0]["package"] == entries[1]["package"]


def test_contribution_addresses_stay_stable_after_saved_package_switch(tmp_path):
    from helpers import ControlModule
    class Controls(ControlModule):
        def contributions(self):
            return [ControlContribution("audio.mute", "Mute", "button", lambda value: None).registration()]
    def addresses(host):
        return [f"{owner}/{contribution.id}" for owner, contribution in host.communication.snapshot.contributions]
    entries = {name: SimpleNamespace(load=lambda: Controls) for name in ("example.audio", "example.audio-v2")}
    path = tmp_path / "config.toml"
    path.write_text('[[modules]]\npackage = "example.audio"\n')
    with patch("kayden.application.configuration.packages", return_value=entries):
        with Runtime.from_config(tomllib.loads(path.read_text())) as host:
            before = addresses(host)
            host.manager.path = path
            host.manager.apply(host, {"example.audio": ["example.audio-v2"]})
            assert addresses(host) == before
        with Runtime.from_config(tomllib.loads(path.read_text())) as host:
            assert addresses(host) == before


def test_duplicate_implicit_ids_are_not_silently_overwritten_when_saving(tmp_path):
    path = tmp_path / "config.toml"
    original = '[[modules]]\npackage = "example.weather"\n[[modules]]\npackage = "example.weather"\n'
    path.write_text(original)
    with pytest.raises(ValueError, match="unique"):
        save_composition_selections({"example.weather": {"package": "example.other-weather"}}, path=path)
    assert path.read_text() == original


def test_bundled_short_form_composition_runs_without_ids_or_bindings(tmp_path):
    from kayden.config import DEFAULT_CONFIG
    from kayden.protocols.events import CoreTextDelta
    from kayden.protocols.presentation import AssistantText
    from kayden.application.configuration import construct
    from test_workflow_composition import Core, UI

    class TextCore(Core):
        def stream(self, messages, tools=None, should_interrupt=None, max_output_tokens=None):
            yield CoreTextDelta("short-form config works")

    values = tomllib.loads(DEFAULT_CONFIG.read_text())
    assert "bindings" not in values
    assert all("id" not in entry for entry in values["modules"])
    ui = UI()
    def make(package, options=None):
        if package == "kayden.tui":
            return ui
        if package == "kayden.deepseek":
            return TextCore()
        if package == "kayden.continuity":
            options = {"database_path": tmp_path / "memory.sqlite3"}
        return construct(package, options)

    with patch("kayden.application.configuration.construct", side_effect=make):
        with Runtime.from_config(values) as host:
            host.run()
            with host.communication.publication():
                assert "kayden.conversation" in host.modules
                assert any(isinstance(event, AssistantText) and event.text == "short-form config works"
                           for event in ui.events)
