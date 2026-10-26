"""Locate Python package manifests without importing their executable modules."""

from importlib.machinery import PathFinder
import json
from pathlib import Path

from kayden.config import tomllib
from kayden_runtime import normalize_module_manifest


def manifest_path(entry):
    """Use the installed entry point's import location, including src editables.

    PathFinder inspects each parent package without executing its __init__.py.
    A package uses module.toml; a single .py module uses <stem>.module.toml.
    Only filesystem installations are supported by this Python loader.
    """
    name = getattr(entry, "module", None)
    if not name:
        return None
    path = None
    parts = name.split(".")
    for index in range(len(parts)):
        spec = PathFinder.find_spec(".".join(parts[:index + 1]), path)
        if spec is None:
            return None
        path = spec.submodule_search_locations
        if index < len(parts) - 1 and path is None:
            return None
    if not spec.origin or not Path(spec.origin).is_file():
        return None
    source = Path(spec.origin)
    return (source.parent / "module.toml" if path is not None
            else source.with_name(source.stem + ".module.toml"))


def read_manifest(entry, *, descriptive=False):
    path = manifest_path(entry)
    if path is None or not path.exists():
        return None
    with path.open("rb") as source:
        raw = source.read(262145)
    if len(raw) > 262144:
        raise ValueError(f"module manifest exceeds 256 KiB: {path}")
    data = tomllib.loads(raw.decode("utf-8"))
    if "entrypoint" in data and data["entrypoint"] != entry.value:
        raise ValueError(f"manifest entrypoint differs from installed entry point: {entry.name}")
    normalized = normalize_module_manifest(data, package=entry.name)
    if descriptive:
        label = data.get("display_name", data.get("name", entry.name))
        description = data.get("description", "")
        if not isinstance(label, str) or not isinstance(description, str):
            raise ValueError("manifest display_name and description must be text")
        return {**normalized, "display_name": label, "description": description}
    return normalized


def manifest_toml(manifest):
    """Render generated operational declarations; no third-party TOML writer."""
    manifest = normalize_module_manifest(manifest)

    def value(item):
        if isinstance(item, dict):
            return "{ " + ", ".join(f"{value(key)} = {value(part)}"
                                    for key, part in sorted(item.items())) + " }"
        if isinstance(item, list):
            return "[" + ", ".join(value(part) for part in item) + "]"
        return json.dumps(item, ensure_ascii=False, allow_nan=False).replace("\x7f", "\\u007f")

    lines = ["schema = 1", f"package = {value(manifest['package'])}"]
    for kind in ("offers", "requires"):
        if not manifest[kind]:
            lines.append(f"{kind} = []")
    for kind in ("offers", "requires"):
        for entry in manifest[kind]:
            lines.extend(("", f"[[{kind}]]"))
            irrelevant = ("optional" if entry["many"] else "minimum") if kind == "requires" else None
            lines.extend(f"{key} = {value(part)}" for key, part in entry.items() if key != irrelevant)
    return "\n".join(lines) + "\n"
