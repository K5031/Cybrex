"""Load and manage instance-based module compositions."""

from copy import deepcopy
from importlib.metadata import entry_points
import logging
import hashlib
import json
from pathlib import Path
import threading
from types import SimpleNamespace

from kayden.config import CONFIG_PATH, load_config, module_instance_id, normalize_module_entry
from kayden.application.manifests import read_manifest
from kayden.support.package_environment import package_changes
from kayden_runtime import (describe_module, replacement_compatibility,
                            validate_module_manifest, validate_permission_rules)


log = logging.getLogger(__name__)


def _stop_constructed_module(module):
    stop = getattr(module, "stop", None)
    if stop is not None:
        try:
            stop()
        except Exception:
            log.exception("Module cleanup failed")


def packages():
    discovered = {}
    for entry in entry_points(group="kayden.modules"):
        if entry.name in discovered:
            raise ValueError(f"duplicate module package: {entry.name}")
        discovered[entry.name] = entry
    return discovered


def _installation_stamp(entry):
    """Recognize reinstallations even when package identity/version is unchanged."""
    distribution = getattr(entry, "dist", None)
    if distribution is None:
        return None
    record = next((file for file in distribution.files or ()
                   if str(file).endswith(".dist-info/RECORD")), None)
    try:
        stat = Path(distribution.locate_file(record)).stat() if record else None
    except OSError:
        stat = None
    return (distribution.metadata.get("Name"), distribution.version,
            (stat.st_dev, stat.st_ino, stat.st_mtime_ns) if stat else None)


def construct(package, options=None, *, verify_manifest=True):
    if not isinstance(package, str) or not package:
        raise ValueError("module package must be non-empty text")
    catalog = packages()
    if package not in catalog:
        raise ValueError(f"unknown installed module package: {package}")
    entry = catalog[package]
    # Reject invalid metadata before executing a factory. The authoring command
    # explicitly bypasses this check so it can regenerate an outdated manifest.
    manifest = read_manifest(entry) if verify_manifest else None
    try:
        factory = entry.load()
        module = factory(**(options or {}))
    except ModuleNotFoundError as error:
        raise ModuleNotFoundError(
            f"cannot load {package}: missing dependency {error.name!r}. "
            "Install the matching optional dependency group."
        ) from error
    try:
        if manifest is not None:
            validate_module_manifest(manifest, module)
    except Exception:
        _stop_constructed_module(module)
        raise
    return module


def load_runtime(values=None):
    from kayden.application.host import Runtime
    path = CONFIG_PATH if values is None else None
    values = load_config() if values is None else deepcopy(values)
    if not isinstance(values, dict):
        raise TypeError("configuration must be a table")
    if "modules" not in values:
        raise ValueError(
            "configuration requires [[modules]] instance tables or a modules = [...] list; convert old "
            "category selections using the example in README.md"
        )
    unknown = set(values) - {"modules", "bindings", "assistant", "permissions"}
    if unknown:
        raise ValueError(f"unsupported configuration keys: {sorted(unknown)}")
    entries = values["modules"]
    if not isinstance(entries, list):
        raise TypeError("modules must be an array of package names or module tables")
    assistant = values.get("assistant", {})
    if not isinstance(assistant, dict) or set(assistant) - {"name"}:
        raise ValueError("assistant must be a table containing only name")
    name = assistant.get("name", "Kayden")
    if (not isinstance(name, str) or not name.strip() or len(name) > 64
            or any(ord(character) < 32 for character in name)):
        raise ValueError("assistant.name must be non-empty text of at most 64 characters")
    rules = values.get("permissions", {})
    validate_permission_rules(rules)
    modules, records = {}, {}
    # Validate all identities before constructing providers (which may allocate
    # hardware or authenticate). Duplicate defaults must fail without side effects.
    for entry in entries:
        entry = normalize_module_entry(entry)
        instance_id = module_instance_id(entry)
        if instance_id in records:
            raise ValueError(
                f"module instance IDs must be unique; duplicate {instance_id!r}. "
                "Supply explicit IDs for multiple instances."
            )
        if not isinstance(entry.get("options", {}), dict):
            raise TypeError("module options must be a table")
        records[instance_id] = {**deepcopy(entry), "id": instance_id}
    try:
        for instance_id, entry in records.items():
            if entry.get("enabled", True):
                modules[instance_id] = construct(entry["package"], entry.get("options", {}))
        return Runtime(
            modules, bindings=values.get("bindings", {}),
            settings={"assistant_name": name.strip(), "permissions": rules},
            manager=CompositionManager(records, path),
        )
    except Exception:
        for module in reversed(list(modules.values())):
            _stop_constructed_module(module)
        raise


class CompositionManager:
    def __init__(self, records, path=None):
        self.records = {identity: {**record, "id": identity} for identity, record in records.items()}
        self.path = path
        self._lock = threading.RLock()
        self._pending = None
        self._disk = Path(path).read_text() if path else None
        self._startup_packages = {name: _installation_stamp(entry) for name, entry in packages().items()}

    def _needs_restart(self, name, entry):
        return name not in self._startup_packages or self._startup_packages[name] != _installation_stamp(entry)

    def _revision(self, runtime):
        data = [self.records, runtime.bindings, runtime.communication.generation,
                Path(self.path).read_text() if self.path else None]
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()

    def inventory(self, runtime):
        installed = []
        for name, entry in sorted(packages().items()):
            info = {"id": name, "name": name, "description": "", "offers": [], "requires": [],
                    "diagnostic": "", "distribution": "", "version": "",
                    "restart_required": self._needs_restart(name, entry)}
            if entry.dist:
                info.update(distribution=entry.dist.metadata.get("Name", ""), version=entry.dist.version)
            try:
                manifest = read_manifest(entry, descriptive=True)
                if manifest is None:
                    info["diagnostic"] = "No manifest: compatibility is unverified"
                else:
                    info.update(name=manifest["display_name"], description=manifest["description"],
                                offers=manifest["offers"], requires=manifest["requires"])
            except (OSError, ValueError, TypeError) as error:
                info["diagnostic"] = str(error)
            installed.append(info)
        states = runtime.instance_states()
        instances = [{**record, "id": identity, "state": states.get(identity, "disabled")}
                     for identity, record in self.records.items()]
        return {"packages": installed, "instances": instances, "bindings": dict(runtime.bindings),
                "revision": self._revision(runtime), "unsaved": self._pending is not None}

    def catalog(self, runtime, *, view="replacements"):
        if view == "inventory":
            return self.inventory(runtime)
        if view != "replacements":
            raise ValueError("unknown catalog view")
        manifests = {}
        for name, entry in packages().items():
            try:
                manifest = read_manifest(entry)
                if manifest is not None:
                    manifests[name] = manifest
            except (OSError, ValueError) as error:
                log.warning("Cannot inspect module %s: %s", name, error)
        catalog = []
        for key, record in self.records.items():
            package = record["package"]
            reference = manifests.get(package)
            if key in runtime.modules:
                registration = runtime.communication.snapshot.modules.get(key)
                module = (SimpleNamespace(offers=lambda: registration.offers,
                                          requirements=registration.requirements)
                          if registration else runtime.modules[key])
                try:
                    reference = describe_module(package, module)
                except (TypeError, ValueError) as error:
                    log.warning("Cannot describe active module %s: %s", key, error)
                    reference = None
            candidates = {package}
            if reference is not None:
                candidates.update(name for name, manifest in manifests.items()
                                  if replacement_compatibility(reference, manifest) == "compatible")
            catalog.append({
                "id": key, "name": key, "multiple": False, "optional": True,
                "options": [{"id": name, "name": name.removeprefix("kayden.")}
                            for name in sorted(candidates)],
                "selected": [package] if key in runtime.modules else [],
            })
        return catalog

    def apply(self, runtime, selections):
        with self._lock, package_changes():
            if self.path and self._disk is None:
                self._disk = Path(self.path).read_text()
            if isinstance(selections, dict) and selections.get("format") == "edits":
                return self._edit(runtime, selections)
            return self._apply_selections(runtime, selections)

    def _edit(self, runtime, change):
        from kayden.config import composition_document, save_composition_document, stage_composition_document
        if change.get("revision") != self._revision(runtime):
            raise ValueError("composition changed; refresh before applying")
        if self.path and Path(self.path).read_text() != self._disk:
            raise ValueError("config.toml changed externally; restart to reconcile it")
        if change.get("retry_save"):
            if self._pending is not None:
                save_composition_document(self.path, self._disk, self._pending)
                self._disk, self._pending = self._pending, None
            return
        if self._pending is not None:
            raise ValueError("save the pending composition before making more changes")
        records = deepcopy(self.records)
        for identity in change.get("remove", []):
            if identity not in records:
                raise ValueError(f"unknown instance: {identity}")
            del records[identity]
        for record in change.get("upsert", []):
            record = normalize_module_entry(record)
            if set(record) - {"id", "package", "enabled", "options"}:
                raise ValueError("unknown module settings")
            identity = module_instance_id(record)
            previous = self.records.get(identity)
            if previous and previous["package"] != record["package"] and previous.get("options"):
                raise ValueError("edit package-specific options in config.toml before replacement")
            if not isinstance(record.get("options", {}), dict) or not isinstance(record.get("enabled", True), bool):
                raise ValueError("invalid module options or enabled state")
            records[identity] = {**record, "id": identity}
        bindings = change.get("bindings", dict(runtime.bindings))
        if not isinstance(bindings, dict):
            raise ValueError("bindings must be a mapping")
        draft = composition_document(self._disk, records, bindings) if self.path else None
        staged = stage_composition_document(self.path, self._disk, draft) if self.path else None
        try:
            replacements = {}
            try:
                for identity in self.records.keys() | records.keys():
                    record = records.get(identity)
                    if record == self.records.get(identity):
                        continue
                    if record and record.get("enabled", True):
                        entry = packages().get(record["package"])
                        if entry is None:
                            raise ValueError(f"unknown installed module package: {record['package']}")
                        if self._needs_restart(record["package"], entry):
                            raise ValueError("restart Kayden before enabling newly installed modules")
                        replacements[identity] = construct(record["package"], record.get("options", {}))
                    elif identity in runtime.modules:
                        replacements[identity] = None
            except Exception:
                for module in replacements.values():
                    _stop_constructed_module(module)
                raise
            # swap owns cleanup after handoff, including failures before publication.
            if replacements or bindings != runtime.bindings:
                runtime.swap(replacements, bindings=bindings)
            self.records = records
            if draft is not None:
                self._pending = draft
                try:
                    save_composition_document(self.path, self._disk, draft, staged=staged)
                except Exception as error:
                    raise RuntimeError(f"Live composition changed but was not saved: {error}. Retry save.") from error
                self._disk, self._pending = draft, None
            failed = [key for key, state in runtime.instance_states().items() if state == "failed"]
            if failed:
                raise RuntimeError(f"Composition applied, but activation failed: {failed}")
        finally:
            if staged:
                Path(staged).unlink(missing_ok=True)

    def _apply_selections(self, runtime, selections):
        """Translate the existing picker form into the same staged edit path."""
        if not isinstance(selections, dict):
            raise TypeError("selections must be a mapping")
        updates = []
        for identity, selected in selections.items():
            if identity not in self.records:
                raise ValueError(f"unknown instance: {identity}")
            names = selected if isinstance(selected, list) else [selected]
            if len(names) > 1:
                raise ValueError("select one package per instance")
            record = self.records[identity]
            if names == ([record["package"]] if identity in runtime.modules else []):
                continue
            updates.append({**record, "package": names[0] if names else record["package"],
                            "enabled": bool(names)})
        if updates:
            return self._edit(runtime, {"revision": self._revision(runtime), "upsert": updates})
