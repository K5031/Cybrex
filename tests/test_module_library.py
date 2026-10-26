from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from typing import Protocol
import pytest

from kayden.application import configuration
from kayden.application.configuration import CompositionManager
from kayden.config import composition_document, module_instance_id, tomllib
from kayden.protocols.packages import LocalPackages
from kayden_runtime import KaydenModule, Requirement, Runtime, offer, protocol, request


@protocol(name="test.library.number", version="1")
class Number(Protocol):
    @request
    def value(self) -> int: ...


class Provider(KaydenModule):
    def value(self):
        return 4

    def offers(self):
        return (offer(Number, self),)


class Consumer(KaydenModule):
    requirements = {"value": Requirement(Number)}


class Browser(KaydenModule):
    requirements = {"packages": Requirement(LocalPackages, optional=True)}
    host_services = {"catalog", "apply_composition"}


@pytest.fixture
def library(tmp_path, monkeypatch):
    types = {"example.number": Provider, "example.consumer": Consumer, "example.browser": Browser}
    entries = {key: SimpleNamespace(name=key, dist=None, load=lambda cls=cls: cls) for key, cls in types.items()}
    monkeypatch.setattr(configuration, "packages", lambda: entries)
    monkeypatch.setattr(configuration, "read_manifest", lambda entry, **kw: None)
    path = tmp_path / "config.toml"
    path.write_text('# preserve this comment\nmodules = ["example.browser", "example.number"]\n\n[assistant]\nname = "Test" # keep name\n')
    records = {name: {"id": name, "package": name} for name in ("example.browser", "example.number")}
    manager = CompositionManager(records, path)
    with Runtime({"example.browser": Browser(), "example.number": Provider()}, manager=manager) as host:
        yield host, manager, path, entries


def change(host, **kwargs):
    port = host.communication.port("example.browser")
    revision = port.host("catalog", view="inventory")["revision"]
    return port.host("apply_composition", {"format": "edits", "revision": revision, **kwargs})


def test_passive_inventory_and_non_ai_management(library):
    host, manager, path, entries = library
    entries["broken"] = SimpleNamespace(name="broken", dist=None, load=lambda: pytest.fail("discovery executed code"))
    inventory = manager.inventory(host)
    assert len(inventory["packages"]) == 4
    assert all(item["diagnostic"] for item in inventory["packages"])
    assert next(item for item in inventory["packages"] if item["id"] == "broken")["restart_required"]
    assert all(item["state"] == "active" for item in inventory["instances"])
    change(host, upsert=[{"id": "second", "package": "example.number"}])
    assert "second" in host.modules
    assert "keep name" in path.read_text() and "preserve this comment" in path.read_text()
    change(host, upsert=[{"id": "second", "package": "example.number", "enabled": False}])
    assert next(item for item in manager.inventory(host)["instances"] if item["id"] == "second")["state"] == "disabled"
    change(host, remove=["second"])
    assert "second" not in manager.records
    assert len(tomllib.loads(path.read_text())["modules"]) == 2


def test_stale_external_changes_and_permissions(library):
    host, manager, path, _ = library
    old = manager.inventory(host)["revision"]
    change(host, upsert=[{"id": "new", "package": "example.number", "enabled": False}])
    with pytest.raises(ValueError, match="refresh"):
        manager.apply(host, {"format": "edits", "revision": old, "remove": ["new"]})
    path.write_text(path.read_text() + "\n# externally changed\n")
    with pytest.raises(ValueError, match="externally"):
        change(host, remove=["new"])
    assert "new" in manager.records
    with pytest.raises(PermissionError):
        host.communication.port("example.number").host("catalog", view="inventory")


def test_ambiguous_and_unsatisfied_composition_does_not_change_config(library):
    host, manager, path, _ = library
    original = path.read_text()
    with pytest.raises(ValueError):
        change(host, upsert=[{"id": "other", "package": "example.number"},
                             {"id": "client", "package": "example.consumer"}])
    assert path.read_text() == original
    assert "client" not in host.modules
    change(host, upsert=[{"id": "client", "package": "example.consumer"}])
    before = path.read_text()
    with pytest.raises(ValueError):
        change(host, remove=["example.number"])
    assert before == path.read_text()
    assert host.communication.port("client").call("value", "value") == 4


def test_save_failure_is_explicit_and_retry_does_not_reswap(library, monkeypatch):
    host, manager, path, _ = library
    import kayden.config as config
    save = config.save_composition_document
    def fail(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(config, "save_composition_document", fail)
    with pytest.raises(RuntimeError, match="Live composition changed but was not saved"):
        change(host, upsert=[{"id": "new", "package": "example.number"}])
    assert "new" in host.modules
    assert manager.inventory(host)["unsaved"]
    with pytest.raises(ValueError, match="pending"):
        change(host, remove=["new"])
    generation = host.communication.generation
    monkeypatch.setattr(config, "save_composition_document", save)
    change(host, retry_save=True)
    assert not manager.inventory(host)["unsaved"]
    assert host.communication.generation == generation
    assert any(module_instance_id(item) == "new" for item in tomllib.loads(path.read_text())["modules"])


def test_activation_failure_is_not_reported_as_active(library):
    host, manager, path, entries = library
    class Failing(Provider):
        def activate(self):
            raise RuntimeError("failed deliberately")
    entries["example.number"].load = lambda: Failing
    with pytest.raises(RuntimeError, match="activation failed"):
        change(host, upsert=[{"id": "bad", "package": "example.number"}])
    assert next(item for item in manager.inventory(host)["instances"] if item["id"] == "bad")["state"] == "failed"


def test_structural_writer_preserves_table_notes_and_options():
    original = '''# app
[[modules]]
package = "example.one" # existing
id = "one"
[modules.options]
value = "secret" # retain
[permissions]
"test.action" = "deny" # policy
'''
    record = {"id": "one", "package": "example.one", "options": {"value": "secret"}, "enabled": False}
    result = composition_document(original, {"one": record, "two": {"id": "two", "package": "example.two"}}, {})
    assert "# policy" in result and "# retain" in result and "# existing" in result
    assert tomllib.loads(result)["modules"][0] == record
    assert "secret" in original  # serialization did not mutate caller data


def test_compact_config_keeps_optional_module_comments():
    original = 'modules = [\n "old", # keep\n # optional module\n # "voice",\n]\n'
    result = composition_document(original, {"old": {"id": "old", "package": "old", "enabled": False},
                                             "new": {"id": "new", "package": "new"}}, {})
    assert '# "voice"' in result and '# optional module' in result and '# keep' in result


def test_staging_failure_prevents_live_change(library, monkeypatch):
    host, manager, path, _ = library
    import kayden.config as config
    monkeypatch.setattr(config, "stage_composition_document", lambda *args: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError, match="disk full"):
        change(host, upsert=[{"id": "new", "package": "example.number"}])
    assert "new" not in host.modules and "new" not in manager.records


def test_newly_installed_packages_require_restart(library):
    host, manager, path, entries = library
    entries["new.package"] = SimpleNamespace(name="new.package", dist=None, load=lambda: pytest.fail("loaded before restart"))
    with pytest.raises(ValueError, match="restart"):
        change(host, upsert=[{"package": "new.package"}])
    assert "new.package" not in host.modules
    assert not list(path.parent.glob(".config.*.tmp"))


def test_composition_permission_denied_at_host_boundary(library):
    from kayden_runtime import PermissionDenied
    host, manager, path, _ = library
    host.permissions._rules["composition.edit"] = "deny"
    with pytest.raises(PermissionDenied):
        change(host, remove=["example.number"])
    assert "example.number" in host.modules


def test_qt_library_dispatches_through_public_services(library):
    import json
    from kayden.modules.qt import Module as Qt
    host, manager, path, _ = library
    frontend = Qt()
    frontend.attach(host.communication.port("example.browser"))
    frontend._library_action("refresh", {})
    with frontend._library_lock:
        pass
    events = frontend._drain_events()
    inventory = json.loads(next(value for kind, value in events if kind == "library"))
    assert not inventory["package_management"]
    frontend._library_action("apply", {"format": "edits", "revision": inventory["revision"],
                                       "upsert": [{"id": "extra", "package": "example.number"}]})
    with frontend._library_lock:
        pass
    assert "extra" in host.modules
    events = frontend._drain_events()
    assert ("library_busy", (False, "")) in events
    latest = json.loads(next(value for kind, value in events if kind == "library"))
    assert latest["revision"] != inventory["revision"]
    frontend._library_action("apply", {"format": "edits", "revision": inventory["revision"], "remove": ["extra"]})
    with frontend._library_lock:
        pass
    assert "extra" in host.modules
    assert any(kind == "library_busy" and "refresh" in value[1] for kind, value in frontend._drain_events())


def test_qt_close_releases_permission_wait_before_joining_worker(monkeypatch):
    import sys
    import threading
    from kayden.modules.qt import Module as Qt
    from kayden.support.widget_session import WidgetSession
    frontend = Qt()
    released = threading.Event()
    def disconnect(*args):
        assert args == ("conversation", "disconnect")
        released.set()
    frontend._port = SimpleNamespace(call=disconnect)
    frontend._library_thread = threading.Thread(target=lambda: released.wait(2))
    frontend._library_thread.start()
    monkeypatch.setitem(sys.modules, "kayden.modules.qt.backend", SimpleNamespace(run_qt=lambda frontend: None))
    frontend.run(WidgetSession(lambda command: None))
    assert released.is_set()
    assert not frontend._library_thread.is_alive()


def test_binding_edits_keep_unrelated_binding_notes():
    original = 'modules = []\n[bindings.one]\nvalue = "first" # first note\n[bindings.two]\nvalue = "second" # second note\n'
    result = composition_document(original, {}, {"one": {"value": "new"}, "two": {"value": "second"}})
    assert '# first note' in result and '# second note' in result
    assert tomllib.loads(result)["bindings"]["one"]["value"] == "new"


def test_reinstalling_same_package_requires_restart(library, monkeypatch):
    host, manager, path, entries = library
    monkeypatch.setattr(configuration, "_installation_stamp", lambda entry: "new-installation")
    item = next(item for item in manager.inventory(host)["packages"] if item["id"] == "example.number")
    assert item["restart_required"]
    with pytest.raises(ValueError, match="restart"):
        change(host, upsert=[{"id": "new", "package": "example.number"}])
    assert "new" not in host.modules
