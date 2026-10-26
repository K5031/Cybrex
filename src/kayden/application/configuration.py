"""Load and manage instance-based module compositions."""

from copy import deepcopy
from importlib.metadata import entry_points
import logging
from types import SimpleNamespace

from kayden.config import CONFIG_PATH, load_config, module_instance_id, normalize_module_entry
from kayden.application.manifests import read_manifest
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
        self.records = records
        self.path = path

    def catalog(self, runtime):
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
        if not isinstance(selections, dict):
            raise TypeError("selections must be a mapping")
        replacements = {}
        updates = {}
        try:
            for key, selected in selections.items():
                if key not in self.records:
                    raise ValueError(f"unknown instance: {key}")
                names = selected if isinstance(selected, list) else [selected]
                if len(names) > 1:
                    raise ValueError("select one package per instance")
                record = self.records[key]
                if names == ([record["package"]] if key in runtime.modules else []):
                    continue
                updates[key] = {**record, "enabled": bool(names)}
                if names:
                    updates[key]["package"] = names[0]
                    if names[0] != record["package"] and record.get("options"):
                        raise ValueError(
                            f"{key}: this instance has package-specific options; "
                            "edit its package and options in config.toml, then restart"
                        )
                    options = record.get("options", {}) if names[0] == record["package"] else {}
                    replacements[key] = construct(names[0], options)
                else:
                    replacements[key] = None
            if replacements:
                runtime.swap(replacements)
        except Exception:
            for key, module in replacements.items():
                if module is not runtime.modules.get(key):
                    _stop_constructed_module(module)
            raise
        self.records.update(updates)
        if self.path and updates:
            from kayden.config import save_composition_selections
            save_composition_selections(updates, path=self.path)
