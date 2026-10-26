import os
import json
import re
import tempfile
import sys

from kayden.support import user_files
from kayden.support.user_files import (
    BASE_DIR as BASE_DIR,
    CHATGPT_AUTH_PATH as CHATGPT_AUTH_PATH,
    CONFIG_DIR, CONFIG_HOME as CONFIG_HOME, CONFIG_PATH,
    CONTINUITY_PATH as CONTINUITY_PATH,
    DATA_DIR as DATA_DIR, DATA_HOME as DATA_HOME,
    DEFAULT_CONFIG as DEFAULT_CONFIG, DEFAULT_PROMPT as DEFAULT_PROMPT,
    PROJECT_ROOT as PROJECT_ROOT, RESOURCES as RESOURCES,
    SYSTEM_PROMPT_PATH, resolve_model_path as resolve_model_path,
)

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

def ensure_config():
    user_files.ensure_config(CONFIG_DIR, CONFIG_PATH, SYSTEM_PROMPT_PATH)


def load_config():
    ensure_config()
    with open(CONFIG_PATH, "rb") as f:
        return tomllib.load(f)


def load_system_prompt():
    ensure_config()
    with open(SYSTEM_PROMPT_PATH) as f:
        return f.read()


def normalize_module_entry(entry: str | dict) -> dict:
    """Expand package-name shorthand without mutating the parsed configuration."""
    if isinstance(entry, str):
        return {"package": entry}
    if not isinstance(entry, dict):
        raise TypeError("each module entry must be a package name or table")
    return dict(entry)


def module_instance_id(entry: str | dict) -> str:
    """Resolve a stable config identity without position-dependent generation."""
    entry = normalize_module_entry(entry)
    package = entry.get("package")
    if not isinstance(package, str) or not package.strip():
        raise ValueError("module package must be non-empty text")
    instance_id = entry.get("id", package)
    if not isinstance(instance_id, str) or not instance_id.strip():
        raise ValueError("module instance IDs must be non-empty strings")
    return instance_id


def _skip_toml_string(text, start):
    """Locate a string's end; tomllib, not this scanner, validates the syntax."""
    quote = text[start]
    multiline = text.startswith(quote * 3, start)
    position = start + (3 if multiline else 1)
    while position < len(text):
        if quote == '"' and text[position] == "\\":
            position += 2
        elif multiline and text.startswith(quote * 3, position):
            position += 3
            while position < len(text) and text[position] == quote:
                position += 1
            return position
        elif not multiline and text[position] == quote:
            return position + 1
        else:
            position += 1
    raise ValueError("cannot locate TOML string end")


def _toml_item_spans(text, start):
    """Find array/table item spans while retaining whitespace and comments."""
    closing = {"[": "]", "{": "}"}
    stack = [closing[text[start]]]
    spans, first, last = [], None, None
    position = start + 1
    while position < len(text):
        char = text[position]
        if char.isspace():
            position += 1
            continue
        if char == "#":
            newline = text.find("\n", position)
            position = len(text) if newline < 0 else newline + 1
            continue
        if len(stack) == 1 and char in (",", stack[0]):
            if first is not None:
                spans.append((first, last))
                first = last = None
            if char == stack[0]:
                return spans, position + 1
            position += 1
            continue
        if first is None:
            first = position
        if char in "\"'":
            position = _skip_toml_string(text, position)
        else:
            if char in closing:
                stack.append(closing[char])
            elif char in "]}":
                if char != stack.pop():
                    raise ValueError("cannot locate TOML container end")
            position += 1
        last = position
    raise ValueError("cannot locate TOML container end")


def _compact_module_spans(text):
    """Locate a root modules array, ignoring lookalikes in strings/comments."""
    position, depth = 0, 0
    assignment = re.compile(r'''[ \t]*(modules|"(?:[^"\\]|\\.)*"|'[^']*')[ \t]*=[ \t]*(\[)''')
    while position < len(text):
        if depth == 0 and (position == 0 or text[position - 1] == "\n"):
            match = assignment.match(text, position)
            if match and "modules" in tomllib.loads(match.group(1) + " = []"):
                return _toml_item_spans(text, match.start(2))[0]
            if text[position:].lstrip(" \t").startswith("["):
                return None  # A root key cannot start after a table header.
        char = text[position]
        if char in "\"'":
            position = _skip_toml_string(text, position)
        elif char == "#":
            newline = text.find("\n", position)
            position = len(text) if newline < 0 else newline + 1
        else:
            if char in "[{":
                depth += 1
            elif char in "]}":
                depth -= 1
            position += 1
    return None


def _update_compact_entry(source, entry, record):
    """Patch only operational selection fields, leaving options verbatim."""
    changes = {}
    package = record["package"]
    if package != entry["package"]:
        changes["package"] = package
        if "id" not in entry:
            changes["id"] = module_instance_id(entry)
    enabled = record.get("enabled", True)
    if enabled != entry.get("enabled", True):
        changes["enabled"] = enabled
    if not changes:
        return source
    if not source.startswith("{"):
        fields = {"package": entry["package"], **changes}
        return "{ " + ", ".join(f"{key} = {json.dumps(value)}" for key, value in fields.items()) + " }"
    spans, _end = _toml_item_spans(source, 0)
    edits = []
    for start, end in spans:
        field = source[start:end]
        parsed = tomllib.loads("field = {" + field + "}")["field"]
        if len(parsed) == 1:
            key = next(iter(parsed))
            if key in changes:
                value_start = start + field.index("=") + 1
                while source[value_start].isspace():
                    value_start += 1
                edits.append((value_start, end, json.dumps(changes.pop(key))))
    if changes:
        # Insert before the last existing field, preserving any trailing comma.
        insertion = spans[-1][0] if spans else 1
        fields = ", ".join(f"{key} = {json.dumps(value)}" for key, value in changes.items())
        edits.append((insertion, insertion, fields + (", " if spans else " ")))
    for start, end, replacement in sorted(edits, reverse=True):
        source = source[:start] + replacement + source[end:]
    return source


def save_composition_selections(updates: dict, path=None) -> None:
    """Patch selections in compact arrays or instance tables, preserving notes."""
    target = os.fspath(path or CONFIG_PATH)
    with open(target, encoding="utf-8") as source:
        original = source.read()
    parsed = tomllib.loads(original)
    entries = [normalize_module_entry(entry) for entry in parsed.get("modules", [])]
    known = {module_instance_id(entry) for entry in entries}
    if len(known) != len(entries):
        raise ValueError("module instance IDs must be unique")
    if set(updates) - known:
        raise ValueError("cannot save selections for unknown module instances")
    compact = _compact_module_spans(original)
    if compact is not None:
        if len(compact) != len(entries):
            raise ValueError("cannot locate compact module entries for saving")
        result = original
        for (start, end), entry in reversed(list(zip(compact, entries))):
            instance_id = module_instance_id(entry)
            if instance_id in updates:
                result = result[:start] + _update_compact_entry(
                    result[start:end], entry, updates[instance_id]
                ) + result[end:]
        _write_composition_selections(target, result, updates)
        return
    lines = original.splitlines(keepends=True)
    blocks = []
    for start, line in enumerate(lines):
        if not re.fullmatch(r"\s*\[\[modules\]\]\s*(?:#.*)?\n?", line):
            continue
        end = start + 1
        while end < len(lines) and not lines[end].lstrip().startswith("["):
            end += 1
        fields = tomllib.loads("".join(lines[start + 1:end]))
        instance_id = module_instance_id(fields)
        if instance_id in updates:
            blocks.append((start + 1, end, instance_id, fields, updates[instance_id]))
    for start, end, instance_id, fields, record in reversed(blocks):
        replacement = []
        found = set()
        values = {"package": json.dumps(record["package"]),
                  "enabled": "true" if record.get("enabled", True) else "false"}
        if "id" not in fields and record["package"] != fields["package"]:
            # Pin the original identity so routes and contribution addresses
            # survive switching packages and restarting the application.
            values["id"] = json.dumps(instance_id)
        for line in lines[start:end]:
            match = re.match(r"\s*(package|enabled)\s*=", line)
            if match:
                key = match.group(1)
                comment = re.search(r"\s+#.*", line)
                suffix = comment.group(0).rstrip("\n") if comment else ""
                replacement.append(f"{key} = {values[key]}{suffix}\n")
                found.add(key)
            else:
                replacement.append(line)
        for key in values.keys() - found:
            replacement.insert(0, f"{key} = {values[key]}\n")
        lines[start:end] = replacement
    result = "".join(lines)
    _write_composition_selections(target, result, updates)


def _write_composition_selections(target, result, updates):
    entries = [normalize_module_entry(entry) for entry in tomllib.loads(result)["modules"]]
    saved = {module_instance_id(entry): entry for entry in entries}
    if len(saved) != len(entries):
        raise ValueError("module instance IDs must be unique")
    for instance_id, record in updates.items():
        if saved[instance_id]["package"] != record["package"]:
            raise ValueError("package selection could not be persisted")
        if saved[instance_id].get("enabled", True) != record.get("enabled", True):
            raise ValueError("enabled selection could not be persisted")
    directory = os.path.dirname(os.path.abspath(target))
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=directory,
                                         prefix=".config.", suffix=".tmp", delete=False) as temporary:
            temporary.write(result)
            temporary_path = temporary.name
        os.chmod(temporary_path, os.stat(target).st_mode)
        os.replace(temporary_path, target)
    finally:
        if temporary_path and os.path.exists(temporary_path):
            os.unlink(temporary_path)


def composition_document(original, records, bindings):
    """Edit complete compositions with TOML's comments and unrelated settings intact."""
    import tomlkit
    document = tomlkit.parse(original)
    entries = document.get("modules", [])
    old = {module_instance_id(entry): entry for entry in entries}

    def update_table(table, record, *, instance=False):
        if instance and "id" not in table and record.get("id") == record.get("package"):
            record = {key: value for key, value in record.items() if key != "id"}
        for key in list(table):
            if key not in record:
                del table[key]
        for key, value in record.items():
            if isinstance(value, dict) and isinstance(table.get(key), (tomlkit.items.Table, tomlkit.items.InlineTable)):
                update_table(table[key], value)
            elif key not in table or table[key] != value:
                table[key] = value
        return table

    if isinstance(entries, tomlkit.items.Array):
        # Keep the compact array itself: replacing it would discard its notes,
        # including commented-out optional modules in the default configuration.
        for index in range(len(entries) - 1, -1, -1):
            identity = module_instance_id(entries[index])
            if identity not in records:
                del entries[index]
            else:
                record = records[identity]
                previous = entries[index]
                if {**normalize_module_entry(previous), "id": identity} != record:
                    table = previous if isinstance(previous, tomlkit.items.InlineTable) else tomlkit.inline_table()
                    entries[index] = update_table(table, record, instance=True)
        for identity, record in records.items():
            if identity not in old:
                entries.append(update_table(tomlkit.inline_table(), record, instance=True))
    else:
        array = tomlkit.aot()
        for identity, record in records.items():
            previous = old.get(identity)
            table = previous if isinstance(previous, tomlkit.items.Table) else tomlkit.table()
            array.append(update_table(table, record, instance=True))
        document["modules"] = array if records else []
    if dict(document.get("bindings", {})) != bindings:
        if "bindings" not in document:
            document["bindings"] = tomlkit.table()
        update_table(document["bindings"], bindings)
    result = tomlkit.dumps(document)
    parsed = tomllib.loads(result)
    saved = {module_instance_id(item): {**normalize_module_entry(item), "id": module_instance_id(item)}
             for item in parsed["modules"]}
    if saved != records:
        raise ValueError("composition configuration could not be serialized")
    return result


def stage_composition_document(path, original, result):
    """Write and fsync a prospective configuration before touching live modules."""
    from pathlib import Path
    path = Path(path)
    if path.read_text() != original:
        raise ValueError("config.toml changed externally; restart to reconcile it")
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                         prefix=".config.", suffix=".tmp", delete=False) as target:
            temporary_path = target.name
            target.write(result)
            target.flush()
            os.fsync(target.fileno())
        os.chmod(temporary_path, path.stat().st_mode)
        return temporary_path
    except Exception:
        if temporary_path and os.path.exists(temporary_path):
            os.unlink(temporary_path)
        raise


def save_composition_document(path, original, result, *, staged=None):
    """Publish a staged configuration, refusing an external edit."""
    from pathlib import Path
    path = Path(path)
    staged = staged or stage_composition_document(path, original, result)
    try:
        if path.read_text() != original:
            raise ValueError("config.toml changed externally; restart to reconcile it")
        os.replace(staged, path)
    finally:
        if os.path.exists(staged):
            os.unlink(staged)
