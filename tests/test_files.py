"""Consistency of translations and descriptions."""

import json
from pathlib import Path

import yaml

FOLDER = Path(__file__).parent.parent / "custom_components" / "clip_detect"


def keys(value, prefix=""):
    """Return all the paths of a nested dictionary."""
    if not isinstance(value, dict):
        return {prefix}
    return {
        key for name, item in value.items() for key in keys(item, f"{prefix}/{name}")
    }


def test_translations():
    """All languages have the same texts and placeholders."""
    strings = json.loads((FOLDER / "strings.json").read_text("utf8"))
    for file in (FOLDER / "translations").glob("*.json"):
        assert keys(json.loads(file.read_text("utf8"))) == keys(strings), file.name


def test_services_are_described():
    """Every field has a text and the other way round."""
    strings = json.loads((FOLDER / "strings.json").read_text("utf8"))["services"]
    services = yaml.safe_load((FOLDER / "services.yaml").read_text("utf8"))
    assert {name: set(item["fields"]) for name, item in services.items()} == {
        name: set(item["fields"]) for name, item in strings.items()
    }


def test_errors_are_translated():
    """Every error used in the code has a text."""
    import re

    texts = json.loads((FOLDER / "strings.json").read_text("utf8"))["exceptions"]
    used = set()
    for file in FOLDER.rglob("*.py"):
        used |= set(
            re.findall(
                r'(?:ClipDetectError|RetryableError)\(\s*"(\w+)"',
                file.read_text("utf8"),
            )
        )
    assert used == set(texts)
