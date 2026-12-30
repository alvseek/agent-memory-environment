"""Checks messages against agent-connector.yaml, the agreement between joro-voice and its connectors.

The file is a copy: the original is agreed between the projects, in the repository that holds them both. When it
changes there, copy it here again; JORO_CONNECTOR_CONTRACT names the original, and then the tests compare the two.
Needs PyYAML.
"""

from pathlib import Path
import re

import yaml

FILE = Path(__file__).resolve().parent / "agent-connector.yaml"
CONTRACT = yaml.safe_load(FILE.read_text(encoding="utf-8"))
_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


def _is(value, name):
    if name in ("integer", "number"):
        return isinstance(value, int if name == "integer" else (int, float)) and not isinstance(value, bool)
    return isinstance(value, _TYPES[name])


def faults(value, schema, where="message"):
    """What is wrong with a value, for the part of JSON Schema that the contract uses."""
    if "$ref" in schema:
        return faults(value, CONTRACT["$defs"][schema["$ref"].rpartition("/")[2]], where)
    if "oneOf" in schema:
        found = [faults(value, each, where) for each in schema["oneOf"]]
        return [] if sum(not each for each in found) == 1 else [f"{where} fits not exactly one form: {found}"]
    found = []
    names = schema.get("type", [])
    if names and not any(_is(value, name) for name in ([names] if isinstance(names, str) else names)):
        return [f"{where} is not {names}: {value!r}"]
    if "const" in schema and value != schema["const"]:
        found.append(f"{where} is not {schema['const']!r}: {value!r}")
    if "enum" in schema and value not in schema["enum"]:
        found.append(f"{where} is none of {schema['enum']}: {value!r}")
    if "minimum" in schema and value < schema["minimum"]:
        found.append(f"{where} is less than {schema['minimum']}: {value!r}")
    if "pattern" in schema and not re.search(schema["pattern"], value):
        found.append(f"{where} does not fit {schema['pattern']}: {value!r}")
    if isinstance(value, dict):
        found += [f"{where} has no {name}" for name in schema.get("required", []) if name not in value]
        for name, each in schema.get("properties", {}).items():
            if name in value:
                found += faults(value[name], each, f"{where}.{name}")
    if isinstance(value, list):
        found += [f"{where} is empty"] if len(value) < schema.get("minItems", 0) else []
        for number, each in enumerate(value):
            found += faults(each, schema.get("items", {}), f"{where}[{number}]")
    return found


def check(message):
    """Raises when a message of either side is not as agreed."""
    schema = CONTRACT["$defs"].get(message.get("kind"))
    found = faults(message, schema) if schema else [f"unknown kind: {message.get('kind')!r}"]
    assert not found, f"{message}: {found}"
