"""Plain-data declarations for discovery, independent of module loading/language."""

from dataclasses import asdict
import hashlib
import json
import re

from .module import Offer, Requirement, capability
from .protocols import Definition, freeze


def protocol_fingerprint(protocol):
    """Hash the complete normalized protocol, including its normalization profile.

    Encoding 1: freeze(asdict(definition)), UTF-8 compact ASCII JSON; bytes in
    the typed frozen tree become lowercase hex. Documentation is already absent
    from Definition. This includes events, contributions, defaults and limits.
    """
    definition = protocol if isinstance(protocol, Definition) else capability(protocol).definition
    encoded = json.dumps(
        [1, freeze(asdict(definition))], ensure_ascii=True, separators=(",", ":"),
        default=lambda value: value.hex(), allow_nan=False,
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"manifest {label} must be non-empty text")
    return value


def _attributes(value):
    if type(value) is not dict:
        raise ValueError("manifest attributes must be a table")
    freeze(value)  # Bound recursion, size, and reject opaque Python objects.

    def copy(item):
        if type(item) in (str, bool, int, float):
            return item
        if type(item) is list:
            return [copy(part) for part in item]
        if type(item) is dict:
            return {key: copy(part) for key, part in sorted(item.items())}
        raise ValueError("manifest attributes must use TOML-compatible data")
    return copy(value)


def normalize_module_manifest(data, *, package=None):
    """Validate a decoded manifest and return only its operational fields."""
    if not isinstance(data, dict) or type(data.get("schema")) is not int or data["schema"] != 1:
        raise ValueError("unsupported module manifest schema")
    allowed = {"schema", "package", "offers", "requires", "name", "display_name",
               "entrypoint", "version", "description", "modes"}
    if set(data) - allowed:
        raise ValueError(f"unknown manifest fields: {sorted(set(data) - allowed)}")
    name = _text(data.get("package"), "package")
    if package is not None and name != package:
        raise ValueError(f"manifest package {name!r} does not match {package!r}")
    result = {"schema": 1, "package": name}
    identities = {}
    for kind in ("offers", "requires"):
        entries = data.get(kind)
        if not isinstance(entries, list):
            raise ValueError(f"manifest {kind} must be an array")
        normalized, seen = [], set()
        for entry in entries:
            fields = {"protocol", "version", "definition", "attributes", "description"}
            if kind == "requires":
                fields |= {"name", "optional", "many", "minimum", "operations"}
            if not isinstance(entry, dict) or set(entry) - fields:
                raise ValueError(f"invalid manifest {kind} entry")
            protocol = _text(entry.get("protocol"), "protocol")
            version = _text(entry.get("version"), "version")
            fingerprint = entry.get("definition")
            if not isinstance(fingerprint, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", fingerprint):
                raise ValueError("manifest definition must be a sha256 fingerprint")
            identity = (version, fingerprint)
            if identities.setdefault(protocol, identity) != identity:
                raise ValueError(f"inconsistent manifest protocol definition: {protocol}")
            item = {"protocol": protocol, "version": version, "definition": fingerprint,
                    "attributes": _attributes(entry.get("attributes", {}))}
            key = protocol
            if kind == "requires":
                key = item["name"] = _text(entry.get("name"), "requirement name")
                for flag in ("optional", "many"):
                    item[flag] = entry.get(flag, False)
                    if type(item[flag]) is not bool:
                        raise ValueError(f"manifest {flag} must be boolean")
                item["minimum"] = entry.get("minimum", 0)
                if (type(item["minimum"]) is not int or item["minimum"] < 0
                        or (not item["many"] and item["minimum"])):
                    raise ValueError("invalid manifest requirement minimum")
                if item["many"]:
                    # Group cardinality is governed solely by minimum. Keep old
                    # manifests readable without treating an ignored flag as drift.
                    item["optional"] = False
                if "operations" in entry:
                    operations = entry["operations"]
                    if (not isinstance(operations, list)
                            or any(not isinstance(op, str) or not op for op in operations)
                            or len(set(operations)) != len(operations)):
                        raise ValueError("invalid manifest operation restriction")
                    item["operations"] = sorted(operations)
            if key in seen:
                raise ValueError(f"duplicate manifest {kind}: {key}")
            seen.add(key)
            normalized.append(item)
        result[kind] = sorted(normalized, key=lambda item: item.get("name", item["protocol"]))
    return result


def describe_module(package, module):
    """Generate discovery data from an instance's actual public declarations.

    This inspects offers/requirements; it does not invoke any offered operation.
    Construct the instance explicitly first, with its normal dependency setup.
    """
    def contract(value):
        return {"protocol": value.contract.id, "version": value.contract.version,
                "definition": protocol_fingerprint(value.contract),
                "attributes": dict(value.attributes)}

    offers = []
    for item in getattr(module, "offers", lambda: ())():
        if not isinstance(item, Offer):
            raise TypeError("offers() must return Offer values")
        offers.append(contract(item))
    requirements = []
    for name, item in getattr(module, "requirements", {}).items():
        if not isinstance(item, Requirement):
            raise TypeError("requirements must contain Requirement values")
        entry = {**contract(item), "name": name, "optional": item.optional,
                 "many": item.many, "minimum": item.minimum}
        if item.operations is not None:
            entry["operations"] = list(item.operations)
        requirements.append(entry)
    return normalize_module_manifest({"schema": 1, "package": package,
                                      "offers": offers, "requires": requirements})


def validate_module_manifest(manifest, module):
    """Reject drift before a loader hands a constructed module to the host."""
    expected = normalize_module_manifest(manifest)
    actual = describe_module(expected["package"], module)
    for kind in ("offers", "requires"):
        if freeze(expected[kind]) != freeze(actual[kind]):
            raise ValueError(f"{expected['package']}: manifest {kind} differ from module declarations")


def replacement_compatibility(reference, candidate):
    """Return compatible/incompatible/unverified for offered contracts only.

    Dependencies never establish equivalence. Extra offers/attributes are allowed;
    all existing offers and their advertised attributes must be preserved.
    Full composition and lifecycle validation remains necessary before activation.
    """
    reference = normalize_module_manifest(reference)
    candidate = normalize_module_manifest(candidate)
    if not reference["offers"]:
        return "unverified"
    available = {item["protocol"]: item for item in candidate["offers"]}
    for expected in reference["offers"]:
        actual = available.get(expected["protocol"])
        if actual is None or any(actual[key] != expected[key] for key in ("version", "definition")):
            return "incompatible"
        if any(key not in actual["attributes"] or freeze(actual["attributes"][key]) != freeze(value)
               for key, value in expected["attributes"].items()):
            return "incompatible"
    return "compatible"
