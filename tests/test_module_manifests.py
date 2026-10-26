from copy import deepcopy
from dataclasses import replace
from importlib.metadata import EntryPoint
from types import SimpleNamespace
from typing import Annotated, Iterator, Protocol
from unittest.mock import Mock, patch
import sys
import subprocess

import pytest

from kayden.application.configuration import CompositionManager, construct
from kayden.application.host import Runtime
from kayden.application.manifests import manifest_path, manifest_toml, read_manifest
from kayden.config import tomllib
from kayden_runtime import (
    Contributions, Doc, Event, Length, Offer, Requirement,
    describe_module, normalize_module_manifest, normalize_protocol, protocol,
    protocol_fingerprint, replacement_compatibility, request, stream,
    validate_module_manifest,
)
from test_composition import Consumer, Provider, WEATHER, TIME


def test_independent_protocols_and_documentation_match_but_operational_changes_do_not():
    @protocol(name="example.weather", version="1")
    class Independent(Protocol):
        """A separately maintained description."""
        @request(description="A documentation edit")
        def forecast(self, *, city: Annotated[str, Doc("renamed docs")]) -> str: ...

    assert protocol_fingerprint(Independent) == protocol_fingerprint(WEATHER)
    original = normalize_protocol(WEATHER)
    for changed in (replace(original, version="2"), replace(original, profile=2),
                    replace(original, operations=(replace(original.operations[0], mode="stream"),))):
        assert protocol_fingerprint(changed) != protocol_fingerprint(original)

    @protocol(name="example.weather", version="1")
    class Constrained(Protocol):
        @request
        def forecast(self, *, city: Annotated[str, Length(maximum=10)]) -> str: ...
    assert protocol_fingerprint(Constrained) != protocol_fingerprint(WEATHER)


def test_fingerprint_covers_binary_defaults_streams_events_and_contributions():
    class Actions(Protocol):
        @request(errors=str)
        def run(self, *, data: bytes = b"\x00\xff") -> bytes: ...

    @protocol(name="example.binary", version="1")
    class Binary(Protocol):
        updated: Event[bytes]
        jobs: Contributions[str, Actions]
        @stream
        def chunks(self) -> Iterator[bytes]: ...

    definition = normalize_protocol(Binary)
    original = protocol_fingerprint(definition)
    assert original == protocol_fingerprint(Binary)
    for changed in (replace(definition, events=()), replace(definition, contributions=()),
                    replace(definition, operations=())):
        assert protocol_fingerprint(changed) != original


def test_multiple_offers_attributes_and_missing_contracts_are_matched_conservatively():
    class Both(Provider):
        def offers(self):
            return (*super().offers(), Offer(TIME, {"now": lambda: 1}))
    one = describe_module("example.one", Provider())
    both = describe_module("example.both", Both())
    assert replacement_compatibility(one, both) == "compatible"
    assert replacement_compatibility(both, one) == "incompatible"
    candidate = deepcopy(one)
    one["offers"][0]["attributes"] = {"mode": "fast"}
    assert replacement_compatibility(one, candidate) == "incompatible"
    candidate["offers"][0]["attributes"] = {"mode": "fast", "extra": True}
    assert replacement_compatibility(one, candidate) == "compatible"
    candidate["offers"][0]["definition"] = "sha256:" + "0" * 64
    assert replacement_compatibility(one, candidate) == "incompatible"


def test_identical_requirements_do_not_make_a_gui_and_logger_interchangeable():
    class GUI(Consumer):
        pass
    class Logger(Consumer):
        pass
    first = describe_module("example.gui", GUI())
    second = describe_module("example.logger", Logger())
    assert first["requires"] == second["requires"]
    assert replacement_compatibility(first, second) == "unverified"
    assert replacement_compatibility(describe_module("empty", object()), second) == "unverified"


def test_manifest_roundtrip_preserves_requirements_and_ignores_descriptions():
    class Module(Provider):
        requirements = {"forecast": Requirement(WEATHER, optional=True, many=True,
                                                minimum=2, operations=("forecast",),
                                                attributes={"🌤": ["🌤", "\x7f", 3, True]})}
    module = Module()
    declaration = describe_module("example.author", module)
    decoded = tomllib.loads(manifest_toml(declaration))
    decoded["description"] = "Documentation can change"
    decoded["offers"][0]["description"] = "More explanatory text"
    validate_module_manifest(decoded, module)
    assert normalize_module_manifest(decoded) == declaration
    assert "optional" not in decoded["requires"][0]
    legacy = deepcopy(decoded)
    legacy["requires"][0]["optional"] = True
    validate_module_manifest(legacy, module)
    for field, value in (("minimum", 1), ("operations", []),
                         ("name", "renamed"), ("attributes", {})):
        bad = deepcopy(decoded)
        bad["requires"][0][field] = value
        with pytest.raises(ValueError, match="manifest requires differ"):
            validate_module_manifest(bad, module)


def test_generated_requirements_only_include_applicable_cardinality_fields():
    class Module(Provider):
        requirements = {"required": Requirement(WEATHER),
                        "optional": Requirement(WEATHER, optional=True),
                        "group": Requirement(WEATHER, many=True, minimum=2)}
    declaration = describe_module("example.author", Module())
    decoded = tomllib.loads(manifest_toml(declaration))
    requirements = {item["name"]: item for item in decoded["requires"]}
    assert requirements["required"]["optional"] is False
    assert requirements["optional"]["optional"] is True
    assert "minimum" not in requirements["required"]
    assert "minimum" not in requirements["optional"]
    assert requirements["group"]["minimum"] == 2
    assert "optional" not in requirements["group"]
    validate_module_manifest(decoded, Module())
    # A relevant single-provider optionality change still counts as drift.
    requirements["required"]["optional"] = True
    with pytest.raises(ValueError, match="manifest requires differ"):
        validate_module_manifest(decoded, Module())


@pytest.mark.parametrize("change", [
    lambda d: d.update(schema=99),
    lambda d: d.update(schema=True),
    lambda d: d.update(offres=[]),
    lambda d: d.update(offers={}),
    lambda d: d["offers"].append(deepcopy(d["offers"][0])),
    lambda d: d["offers"][0].update(definition="not-a-hash"),
    lambda d: d["offers"][0].update(attributes={"bad": object()}),
])
def test_malformed_manifests_are_rejected(change):
    data = describe_module("example.provider", Provider())
    change(data)
    with pytest.raises(ValueError):
        normalize_module_manifest(data)


def test_conflicting_protocol_definitions_inside_manifest_are_rejected():
    data = describe_module("example.provider", Provider())
    data["requires"] = [{**data["offers"][0], "name": "weather", "version": "2"}]
    with pytest.raises(ValueError, match="inconsistent manifest protocol"):
        normalize_module_manifest(data)


@pytest.mark.parametrize("as_package", [False, True])
def test_discovery_reads_files_without_executing_parent_or_candidate(tmp_path, monkeypatch, as_package):
    parent = tmp_path / "unloaded_extension"
    parent.mkdir()
    (parent / "__init__.py").write_text('raise AssertionError("parent imported")\n')
    if as_package:
        target = parent / "provider"
        target.mkdir()
        (target / "__init__.py").write_text('raise AssertionError("candidate imported")\n')
        path = target / "module.toml"
    else:
        (parent / "provider.py").write_text('raise AssertionError("candidate imported")\n')
        path = parent / "provider.module.toml"
    entry = EntryPoint("thirdparty.weather", "unloaded_extension.provider:Module", "kayden.modules")
    declaration = describe_module(entry.name, Provider())
    path.write_text(manifest_toml(declaration))
    monkeypatch.syspath_prepend(str(tmp_path))
    assert manifest_path(entry) == path
    assert read_manifest(entry) == declaration
    assert not any(name.startswith("unloaded_extension") for name in sys.modules)
    path.write_text(manifest_toml({**declaration, "package": "other.package"}))
    with pytest.raises(ValueError, match="does not match"):
        read_manifest(entry)
    path.write_text("x" * 262145)
    with pytest.raises(ValueError, match="256 KiB"):
        read_manifest(entry)


def test_all_bundled_manifests_match_bound_implementation_declarations():
    # Bind declarations without acquiring devices, credentials or model weights.
    # The loader/check command separately validates fully initialized instances.
    code = '''
import sys
from importlib.metadata import distribution
from importlib.metadata import EntryPoint
from pathlib import Path
from types import ModuleType
from kayden.application.manifests import read_manifest
from kayden.config import tomllib
from kayden_runtime import validate_module_manifest
llama = ModuleType("llama_cpp")
llama.Llama = object
sys.modules["llama_cpp"] = llama
entries = [e for e in distribution("kayden").entry_points if e.group == "kayden.modules"]
assert entries
starter = Path("examples/modules").resolve()
sys.path.insert(0, str(starter / "src"))
declared = tomllib.loads((starter / "pyproject.toml").read_text())["project"]["entry-points"]["kayden.modules"]
entries.extend(EntryPoint(name, target, "kayden.modules") for name, target in declared.items())
for entry in entries:
    manifest = read_manifest(entry)
    assert manifest is not None, entry.name
    factory = entry.load()
    validate_module_manifest(manifest, factory.__new__(factory))
'''
    from pathlib import Path
    result = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr


def test_real_catalog_filters_context_providers_without_loading_candidates(monkeypatch):
    from kayden.modules.cloud_context import Module as Context
    from kayden.modules.qt import Module as Qt
    manager = CompositionManager({
        "budget": {"package": "kayden.cloud_context"},
        "ui": {"package": "kayden.qt"},
        "disabled": {"package": "kayden.cloud_context", "enabled": False},
    })
    host = Runtime({"budget": Context(), "ui": Qt()}, manager=manager)
    # No start: the test isolates discovery from the rest of an AI composition.
    monkeypatch.setattr(EntryPoint, "load", Mock(side_effect=AssertionError("candidate loaded")))
    catalog = manager.catalog(host)
    assert [row["id"] for row in catalog] == ["budget", "ui", "disabled"]
    assert {item["id"] for item in catalog[0]["options"]} == {
        "kayden.cloud_context", "kayden.local_context",
    }
    assert [item["id"] for item in catalog[1]["options"]] == ["kayden.qt"]
    assert catalog[2]["options"] == catalog[0]["options"]
    assert catalog[2]["selected"] == []


def test_missing_or_broken_metadata_keeps_configured_choice_and_does_not_load(caplog):
    entries = {name: SimpleNamespace(name=name) for name in ("current", "missing", "broken")}
    def read(entry):
        if entry.name == "broken":
            raise ValueError("invalid manifest")
        return None
    manager = CompositionManager({"my-instance": {"package": "current"}})
    host = Runtime({"my-instance": Provider()}, manager=manager)
    with patch("kayden.application.configuration.packages", return_value=entries), \
            patch("kayden.application.configuration.read_manifest", side_effect=read):
        assert manager.catalog(host)[0]["options"] == [{"id": "current", "name": "current"}]
    assert "broken" in caplog.text


def test_stale_manifest_cleans_up_and_preserves_running_module_and_config(tmp_path):
    old, rejected = Provider("old"), Provider("new")
    entries = {
        "example.old": SimpleNamespace(name="example.old", load=lambda: lambda: old),
        "example.new": SimpleNamespace(name="example.new", load=lambda: lambda: rejected),
    }
    stale = describe_module("example.new", rejected)
    stale["offers"][0]["definition"] = "sha256:" + "0" * 64
    def read(entry):
        return stale if entry.name == "example.new" else None
    config = tmp_path / "config.toml"
    config.write_text('modules = ["example.old"]\n')
    with patch("kayden.application.configuration.packages", return_value=entries), \
            patch("kayden.application.configuration.read_manifest", side_effect=read):
        with Runtime.from_config(tomllib.loads(config.read_text())) as host:
            host.manager.path = config
            with pytest.raises(ValueError, match="manifest offers differ"):
                host.manager.apply(host, {"example.old": ["example.new"]})
            assert rejected.stopped and not old.stopped
            assert host.modules["example.old"] is old
            assert host.manager.records["example.old"]["package"] == "example.old"
            assert config.read_text() == 'modules = ["example.old"]\n'


def test_declared_match_still_requires_successful_composition_before_swap():
    class NeedsClock(Provider):
        requirements = {"clock": Requirement(TIME)}
    old, good, broken = Provider("old"), Provider("new"), NeedsClock()
    modules = {"old": old, "new": good, "broken": broken}
    entries = {name: SimpleNamespace(name=name, load=lambda m=module: lambda: m)
               for name, module in modules.items()}
    declarations = {name: describe_module(name, module) for name, module in modules.items()}
    with patch("kayden.application.configuration.packages", return_value=entries), \
            patch("kayden.application.configuration.read_manifest",
                  side_effect=lambda entry: declarations[entry.name]):
        with Runtime.from_config({"modules": [{"id": "service", "package": "old"}]}) as host:
            choices = host.manager.catalog(host)[0]["options"]
            assert {item["id"] for item in choices} == {"old", "new", "broken"}
            with pytest.raises(ValueError, match="requires example.time"):
                host.manager.apply(host, {"service": ["broken"]})
            assert host.modules["service"] is old and not old.stopped
            assert broken.stopped
            host.manager.apply(host, {"service": ["new"]})
            assert host.modules["service"] is good and old.stopped
            assert host.manager.records["service"]["package"] == "new"


def test_invalid_manifest_rejected_before_constructor():
    load = Mock(side_effect=AssertionError("must not load"))
    with patch("kayden.application.configuration.packages",
               return_value={"bad": SimpleNamespace(load=load)}), \
            patch("kayden.application.configuration.read_manifest", side_effect=ValueError("bad manifest")):
        with pytest.raises(ValueError, match="bad manifest"):
            construct("bad")
    load.assert_not_called()


def test_generation_can_repair_stale_metadata_and_stops_instance(tmp_path, capsys):
    from kayden.cli import main
    instance = Provider()
    entry = SimpleNamespace(load=lambda: lambda: instance)
    target = tmp_path / "module.toml"
    with patch("kayden.application.configuration.packages", return_value={"example.weather": entry}), \
            patch("kayden.application.configuration.read_manifest", side_effect=ValueError("stale")):
        assert main(["module", "manifest", "example.weather", "--output", str(target)]) == 0
    assert instance.stopped
    validate_module_manifest(tomllib.loads(target.read_text()), Provider())
    assert main(["module", "manifest", "example.weather", "--options", "[]"]) == 1
    assert "JSON object" in capsys.readouterr().err


def test_manifest_stdout_is_not_polluted_by_constructor_diagnostics(capsys):
    from kayden.cli import main
    def factory():
        print("initializing provider")
        return Provider()
    entry = SimpleNamespace(load=lambda: factory)
    with patch("kayden.application.configuration.packages", return_value={"example.weather": entry}):
        assert main(["module", "manifest", "example.weather"]) == 0
    output = capsys.readouterr()
    validate_module_manifest(tomllib.loads(output.out), Provider())
    assert "initializing provider" in output.err
