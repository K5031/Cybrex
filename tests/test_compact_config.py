"""Compact and table config forms resolve to the same stable composition."""
from copy import deepcopy
from unittest.mock import patch

import pytest

from kayden.config import module_instance_id, normalize_module_entry, save_composition_selections, tomllib
from kayden.application.host import Runtime
from test_optional_instance_ids import factories


def test_compact_mixed_array_loads_options_and_bindings_without_mutating_input():
    values = tomllib.loads('''
modules = [
    "example.client",
    { id = "forecast", package = "example.weather", options = { value = "snow" } },
    { package = "example.not-installed", enabled = false },
]
[bindings."example.client"]
forecast = "forecast"
''')
    original = deepcopy(values)
    with patch("kayden.application.configuration.packages", return_value=factories()):
        with Runtime.from_config(values) as host:
            assert set(host.modules) == {"example.client", "forecast"}
            assert host.communication.port("example.client").call("forecast", "forecast", city="London") == "London: snow"
            assert host.manager.records["forecast"]["options"] == {"value": "snow"}
    assert values == original


@pytest.mark.parametrize("entries", [
    ["example.weather", "example.weather"],
    ["example.weather", {"package": "example.weather"}],
    ["example.weather", {"package": "example.other-weather", "id": "example.weather"}],
    ["example.weather", {"package": "example.weather", "enabled": False}],
])
def test_mixed_entry_collisions_fail_before_constructing_providers(entries):
    with patch("kayden.application.configuration.construct") as construct:
        with pytest.raises(ValueError, match="unique"):
            Runtime.from_config({"modules": entries})
    construct.assert_not_called()


@pytest.mark.parametrize("entry", ["", " ", None, True, 3, [], {}])
def test_invalid_shorthand_is_rejected(entry):
    with pytest.raises((ValueError, TypeError)):
        module_instance_id(entry)


def test_normalization_is_shallow_data_copy_not_input_mutation():
    assert normalize_module_entry("example.weather") == {"package": "example.weather"}
    entry = {"id": "a", "package": "example.weather"}
    normalized = normalize_module_entry(entry)
    assert normalized == entry and normalized is not entry


@pytest.mark.parametrize("key", ["modules", '"modules"', "'modules'", '"\\u006dodules"'])
def test_saved_package_change_pins_original_id_and_preserves_untouched_text(tmp_path, key):
    path = tmp_path / "config.toml"
    original = f'''# keep note
{key} = [
    'example.weather', # keep inline note
    {{ package = "example.client", options = {{ nested = ["],", "#", "{{}}"] }} }},
]
[bindings."example.client"]
forecast = "example.weather"
[assistant]
name = "Ahri"
'''
    path.write_text(original)
    path.chmod(0o600)
    save_composition_selections({"example.weather": {"package": "example.other-weather"}}, path=path)
    text = path.read_text()
    entries = tomllib.loads(text)["modules"]
    assert entries[0] == {"id": "example.weather", "package": "example.other-weather"}
    assert entries[1] == tomllib.loads(original)["modules"][1]
    assert text.replace(text[text.index("{ package"):text.index(", # keep")], "'example.weather'") == original
    assert path.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("value", ['"example.weather"', "'example.weather'", '"""example.weather"""', "'''example.weather'''"])
def test_disabling_then_enabling_string_preserves_identity_and_other_strings(tmp_path, value):
    path = tmp_path / "config.toml"
    path.write_text(f'modules = [{value}, "example.client"] # tail\n')
    save_composition_selections({"example.weather": {"package": "example.weather", "enabled": False}}, path=path)
    entry = tomllib.loads(path.read_text())["modules"][0]
    assert entry == {"package": "example.weather", "enabled": False}
    save_composition_selections({"example.weather": {"package": "example.weather", "enabled": True}}, path=path)
    entries = tomllib.loads(path.read_text())["modules"]
    assert module_instance_id(entries[0]) == "example.weather"
    assert entries[0]["enabled"]
    assert entries[1] == "example.client"
    assert path.read_text().endswith('"example.client"] # tail\n')


def test_inline_update_preserves_options_and_formatting_verbatim(tmp_path):
    path = tmp_path / "config.toml"
    options = '''options = { note = """one
modules = ["not-a-root-key"]
two""", nested = [{ keys = ["]", "#", "},"] }], timestamp = 2026-10-25T12:30:00Z }'''
    original = '# keep\nmodules = [{ id = "weather", package = "example.weather", ' + options + ' }, "example.client"]\n'
    path.write_text(original)
    save_composition_selections({"weather": {"package": "example.other-weather", "enabled": False}}, path=path)
    text = path.read_text()
    entry = tomllib.loads(text)["modules"][0]
    assert entry["package"] == "example.other-weather" and entry["enabled"] is False
    assert entry["id"] == "weather"
    assert options in text
    assert entry["options"] == tomllib.loads(original)["modules"][0]["options"]


def test_array_scanner_ignores_commented_and_multiline_string_lookalikes(tmp_path):
    path = tmp_path / "config.toml"
    prefix = '''# modules = ["fake-comment"]
description = """Explanation:
modules = ["fake-string"]
"""
'''
    path.write_text(prefix + 'modules = ["example.weather"]\n')
    save_composition_selections({"example.weather": {"package": "example.weather", "enabled": False}}, path=path)
    assert path.read_text().startswith(prefix)
    assert not tomllib.loads(path.read_text())["modules"][0]["enabled"]


def test_two_changed_inline_entries_preserve_implicit_ids_and_bindings_on_restart(tmp_path):
    from test_composition import Provider
    path = tmp_path / "config.toml"
    path.write_text('''modules = [
    { package = "example.weather", options = { value = "sun" } },
    { id = "other", package = "example.weather", options = { value = "rain" } },
    "example.client",
]
[bindings."example.client"]
forecast = "example.weather"
''')
    catalog = factories()
    catalog["example.other-weather"].load = lambda: Provider
    with patch("kayden.application.configuration.packages", return_value=catalog):
        with Runtime.from_config(tomllib.loads(path.read_text())) as host:
            host.manager.path = path
            host.manager.apply(host, {"example.weather": ["example.other-weather"], "other": []})
        with Runtime.from_config(tomllib.loads(path.read_text())) as restarted:
            assert set(restarted.modules) == {"example.weather", "example.client"}
            assert restarted.modules["example.weather"].value == "sun"
            assert restarted.manager.records["other"]["options"] == {"value": "rain"}


@pytest.mark.parametrize("modules", ['["example.weather", "example.weather"]', '["example.weather", { package = "example.weather" }]'])
def test_duplicate_entries_are_not_overwritten_on_save(tmp_path, modules):
    path = tmp_path / "config.toml"
    original = f"modules = {modules}\n"
    path.write_text(original)
    with pytest.raises(ValueError, match="unique"):
        save_composition_selections({"example.weather": {"package": "example.other-weather"}}, path=path)
    assert path.read_text() == original


def test_noop_save_keeps_compact_strings_and_inline_tables_byte_for_byte(tmp_path):
    path = tmp_path / "config.toml"
    original = 'modules = ["example.weather", {package="example.client"}] # note\n'
    path.write_text(original)
    save_composition_selections({"example.weather": {"package": "example.weather", "enabled": True}}, path=path)
    assert path.read_text() == original


def test_unknown_instance_save_is_rejected_without_changing_file(tmp_path):
    path = tmp_path / "config.toml"
    original = 'modules = ["example.weather"]\n'
    path.write_text(original)
    with pytest.raises(ValueError, match="unknown"):
        save_composition_selections({"unknown": {"package": "example.client"}}, path=path)
    assert path.read_text() == original
