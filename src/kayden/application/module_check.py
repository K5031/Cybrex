"""Development-time validation of installed module declarations."""

import logging
from pathlib import Path

from kayden.application.configuration import construct, load_runtime
from kayden.config import module_instance_id, normalize_module_entry, tomllib
from kayden.protocols.tools import ToolProvider
from kayden_runtime import Composition, Offer, Requirement, describe_module, normalize_protocol


log = logging.getLogger(__name__)
TOOL_PROTOCOL_NAME = normalize_protocol(ToolProvider).name


def _stop(module):
    stop = getattr(module, "stop", None)
    if stop is not None:
        try:
            stop()
        except Exception:
            log.exception("Module cleanup failed during check")


def _unavailable(**_kwargs):
    raise RuntimeError("checker dependencies cannot be invoked")


class _Dependency:
    def __init__(self, contract, attributes):
        self.exported = Offer(contract, {name: _unavailable for name in contract.operations},
                              attributes=attributes)

    def offers(self):
        return (self.exported,)


def _isolated_snapshot(package, module):
    """Use inert dependency declarations so stage can check the target in isolation."""
    requirements = dict(getattr(module, "requirements", {}))
    offered = tuple(getattr(module, "offers", lambda: ())())
    if any(not isinstance(item, Offer) for item in offered):
        raise TypeError(f"{package}: offers() must return Offer values")
    modules = {package: module}
    bindings = {}
    for index, (alias, requirement) in enumerate(requirements.items()):
        if not isinstance(requirement, Requirement):
            raise TypeError(f"{alias}: requirements must contain Requirement values")
        matching_self = [item for item in offered if item.contract == requirement.contract
                         and all(item.attributes.get(key) == value
                                 for key, value in requirement.attributes.items())]
        selected = [package] if matching_self else []
        minimum = requirement.minimum if requirement.many else (0 if requirement.optional else 1)
        while len(selected) < minimum:
            stub_id = f"__check_dependency_{index}_{len(selected)}"
            modules[stub_id] = _Dependency(requirement.contract, requirement.attributes)
            selected.append(stub_id)
        bindings[alias] = selected if requirement.many else (selected[0] if selected else [])
    return Composition().stage(modules, {package: bindings})


def _tool_names(snapshot, owners):
    names = set()
    for owner, contribution in snapshot.contributions:
        if owner not in owners or contribution.protocol.id != TOOL_PROTOCOL_NAME:
            continue
        descriptor = contribution.data
        name = descriptor["name"]
        schema = descriptor["schema"]
        if schema.get("type") != "function" or not isinstance(schema.get("function"), dict):
            raise ValueError(f"{owner}.{contribution.id}: tool schema must describe a function")
        function = schema["function"]
        if function.get("name") != name:
            raise ValueError(f"{owner}.{contribution.id}: tool name differs from schema")
        parameters = function.get("parameters")
        if not isinstance(parameters, dict) or parameters.get("type") != "object":
            raise ValueError(f"{owner}.{contribution.id}: tool parameters must be an object schema")
        properties = parameters.get("properties", {})
        required = parameters.get("required", [])
        if not isinstance(properties, dict) or not isinstance(required, list) or (
            any(not isinstance(field, str) or field not in properties for field in required)
        ):
            raise ValueError(f"{owner}.{contribution.id}: invalid tool properties or required fields")
        if name in names:
            raise ValueError(f"duplicate model-visible tool name: {name}")
        names.add(name)
    return sorted(names)


def check_module(package, options=None):
    module = construct(package, options)
    try:
        snapshot = _isolated_snapshot(package, module)
        registration = snapshot.modules[package]
        return {
            "package": package,
            "offers": sorted(item.contract.id for item in registration.offers),
            "requirements": sorted((alias, item.contract.id)
                                   for alias, item in registration.requirements.items()),
            "tools": _tool_names(snapshot, {package}),
            "scope": "isolated declarations; external providers and bindings not checked",
        }
    finally:
        _stop(module)


def generate_manifest(package, options=None):
    """Authoring operation: construct normally, inspect declarations, and stop."""
    module = construct(package, options, verify_manifest=False)
    try:
        return describe_module(package, module)
    finally:
        _stop(module)


def check_configured_module(package, path):
    with Path(path).open("rb") as source:
        values = tomllib.load(source)
    instances = []
    for item in values.get("modules", []):
        entry = normalize_module_entry(item)
        if entry.get("package") == package and entry.get("enabled", True):
            instances.append(module_instance_id(entry))
    if not instances:
        raise ValueError(f"{package} has no enabled instance in {path}")
    runtime = load_runtime(values)
    try:
        snapshot = runtime.communication.stage(runtime.modules, runtime.bindings)
        _tool_names(snapshot, set(snapshot.modules))
        return {
            "package": package,
            "offers": sorted({item.contract.id for instance in instances
                              for item in snapshot.modules[instance].offers}),
            "requirements": sorted({(alias, item.contract.id) for instance in instances
                                    for alias, item in snapshot.modules[instance].requirements.items()}),
            "tools": _tool_names(snapshot, set(instances)),
            "scope": f"composition in {path}; no modules activated",
        }
    finally:
        for module in reversed(list(runtime.modules.values())):
            _stop(module)
