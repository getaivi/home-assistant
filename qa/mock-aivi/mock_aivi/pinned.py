"""Custom templates: ``GET /widgets/{slug}/template`` and
``GET /activities/{slug}/template`` (the version a widget or Live Activity
draws), and the pushes of values to one. The requests and answers are held
to the schema like every other route's; the values are checked here
against the template's own ``inputs``, which the schema can't know.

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
from werkzeug.wrappers import Response

from . import state
from .pushes import record
from .responses import detail, json_response

ROUTE = re.compile(r"^/(widgets|activities)/([^/]+)/template$")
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


def _listed(collection: str, slug: str) -> dict[str, str] | None:
    listed = state.widgets() if collection == "widgets" else state.activities()
    return next((item for item in listed if item["slug"] == slug), None)


def is_custom(collection: str, slug: str) -> bool:
    """Whether ``slug`` is listed with ``"template": "custom"``."""
    item = _listed(collection, slug)
    return item is not None and item["template"] == "custom"


def pinned(collection: str, slug: str) -> Response:
    """``GET /{collection}/{slug}/template``: the version ``slug`` draws,
    or the refusal ``POST /admin/templates`` set for it."""
    if _listed(collection, slug) is None:
        noun = "Widget" if collection == "widgets" else "Activity"
        return detail(404, f"{noun} not found")
    with state.LOCK:
        switches = dict(state.TEMPLATES.get((collection, slug), {}))
    code = switches.get("refuse")
    body = pinned_body(
        collection,
        slug,
        revision=switches.get("revision", 0),
        draft=switches.get("draft", False),
    )
    if body is None:
        code = "not_custom_template"
    if code is not None:
        status, text = REFUSALS[code]
        return json_response(status, {"detail": text, "code": code})
    return json_response(200, body)


def patch_custom(collection: str, slug: str, body: dict[str, Any]) -> Response:
    """``PATCH`` of a custom widget or Live Activity: its values, checked
    against the inputs of the version it draws."""
    content = body["content"]
    if "template" in content:
        noun = "widget" if collection == "widgets" else "activity"
        return detail(
            400,
            f"Template mismatch: this {noun} draws a custom template, so its"
            ' content is its inputs, with no "template".',
        )
    values = {k: v for k, v in content.items() if k != "tap_url"}
    if errors := values_errors(collection, slug, values):
        # Aivi's detail names no value; this one does, for the status page.
        named = "; ".join(f"{e['pointer'] or '/'}: {e['message']}" for e in errors)
        return json_response(
            422,
            {
                "detail": f"The values don't match the template's inputs: {named}",
                "code": "values_invalid",
                "errors": errors,
                "warnings": [],
            },
        )
    if collection == "widgets":
        extra = {}
        with state.LOCK:
            if "stale_after" in body:
                state.STALE_AFTER[slug] = body["stale_after"]
                extra["stale_after"] = body["stale_after"]
            stale_after = state.STALE_AFTER.get(slug)
        record(slug, content, **extra)
        return json_response(200, {"content": content, "stale_after": stale_after})
    lifecycle = body["state"]
    with state.LOCK:
        if lifecycle == "ONGOING":
            state.ONGOING.setdefault(slug, str(uuid.uuid4()))
        else:
            state.ONGOING.pop(slug, None)
    record(f"{slug} (activity) · {lifecycle}", content, activity=slug)
    return json_response(200, {"state": lifecycle, "content": content})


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
