"""Custom templates: ``GET /widgets/{slug}/template`` and
``GET /activities/{slug}/template`` (the version a widget or Live Activity
draws), and the pushes of values to one. Aivi keeps these out of its
OpenAPI document until custom templates launch (``contract/
custom-templates.md``), so they are answered here, outside the schema
check, and the values are checked against the template's own ``inputs``.

The documents in ``templates/`` are Discover templates (Car Charging,
Parcels, and the deeply nested Medication, Departures and Match) cut down
to what the integration reads: ``inputs``, ``actions`` and the default
scenario's values.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

ROUTE = re.compile(r"^/(widgets|activities)/([^/]+)(/template)?$")
TEMPLATES = Path(__file__).parent / "templates"

#: (collection, slug) -> (the template's name, its version, its document).
PINNED: dict[tuple[str, str], tuple[str, str, str]] = {
    ("widgets", "ev"): ("Car Charging", "1.0", "car-charging-widget"),
    ("widgets", "parcels"): ("Parcels", "1.2", "parcels-widget"),
    ("widgets", "pills"): ("Medication", "1.0", "medication-widget"),
    ("widgets", "commute"): ("Departures", "1.0", "departures-widget"),
    ("widgets", "match"): ("Match", "1.0", "match-widget"),
    ("activities", "ev-charge"): ("Car Charging", "1.0", "car-charging-activity"),
}

#: The refusals ``POST /admin/templates`` can set, as Aivi answers them.
REFUSALS: dict[str, tuple[int, str]] = {
    "version_unavailable": (404, "This template version isn't available."),
    "template_removed": (410, "This template was taken down."),
    "rendering_disabled": (503, "Custom templates are switched off for now."),
    "not_custom_template": (404, "This widget doesn't use a custom template."),
}


@cache
def document(file: str) -> dict[str, Any]:
    return json.loads((TEMPLATES / f"{file}.json").read_text())


def pinned_body(
    collection: str, slug: str, *, revision: int = 0, draft: bool = False
) -> dict[str, Any] | None:
    """The ``200`` of ``GET .../template`` for ``slug``, or ``None`` when it
    draws no custom template here. ``revision`` edits a draft in place:
    the same version id under another hash, as Develop does."""
    if (collection, slug) not in PINNED:
        return None
    name, number, file = PINNED[collection, slug]
    doc = document(file)
    canonical = json.dumps(doc, sort_keys=True, separators=(",", ":"))
    return {
        "template_id": str(uuid.uuid5(uuid.NAMESPACE_URL, file)),
        "version_id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"{file}@{number}")),
        "name": name,
        "number": None if draft else number,
        "released": not draft,
        "hash": hashlib.sha256(f"{canonical}#{revision}".encode()).hexdigest(),
        "document": doc,
    }


def _settle(schema: Any) -> Any:
    """``inputs`` as plain JSON Schema, read as Aivi reads it: a required
    property with a default may be left out (the default applies), and a
    nullable input's ``enum`` takes null too."""
    if isinstance(schema, list):
        return [_settle(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    out = {key: _settle(value) for key, value in schema.items()}
    kinds = schema.get("type")
    if (
        isinstance(schema.get("enum"), list)
        and isinstance(kinds, list)
        and "null" in kinds
    ):
        out["enum"] = [*schema["enum"], None]
    properties = schema.get("properties")
    if isinstance(properties, dict) and isinstance(schema.get("required"), list):
        out["required"] = [
            name
            for name in schema["required"]
            if not (
                isinstance(properties.get(name), dict) and "default" in properties[name]
            )
        ]
    return out


def values_errors(collection: str, slug: str, values: Any) -> list[dict[str, str]]:
    """Where ``values`` don't fit the inputs, as Aivi's ``values_invalid``
    errors: a JSON pointer into the values and a message."""
    _, _, file = PINNED[collection, slug]
    validator = Draft202012Validator(_settle(document(file)["inputs"]))
    return [
        {
            "pointer": "".join(f"/{part}" for part in error.absolute_path),
            "message": error.message,
        }
        for error in sorted(validator.iter_errors(values), key=lambda e: e.path)
    ]
