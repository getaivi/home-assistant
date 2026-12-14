"""Values for a custom template's inputs: what Home Assistant reads,
brought to what the input takes, and the check a fixed value passes
before it is stored.

``coerce`` is lenient, as every slot's coercer is: a reading is clamped or
cut to fit where that keeps its meaning (a number to the input's bounds,
text to its ``maxLength``, a list to its ``maxItems``) and is nothing
otherwise, so the slot falls back and a push is never refused for a
reading. ``literal_problem`` is strict: a value typed into the panel must
fit its input as it is, and the panel says why when it does not.
"""

from __future__ import annotations

import ast
import json
from datetime import date, datetime
from typing import Any, Final

from homeassistant.util import dt as dt_util

from ..sources import renders_to_nothing
from ..values import as_bool, finite_number, wire_number, wire_timestamp, wire_url
from .schema import InputSpec

#: A URL input without a ``maxLength`` of its own: as long as a link can
#: reasonably be (Aivi caps the whole push).
URL_MAX: Final = 2048

#: The longest text read as JSON for an array or object input: Aivi
#: takes at most 65,536 bytes of values.
JSON_MAX: Final = 65_536


def _parsed(value: Any) -> Any:
    """Text holding JSON (or a Python literal, as a template that prints
    a list without ``tojson`` gives) as its value; anything else as is."""
    if not isinstance(value, str):
        return value
    text = value.strip()
    if not text or len(text) > JSON_MAX:
        return None
    try:
        return json.loads(text)
    except ValueError:
        try:
            return ast.literal_eval(text)
        except (ValueError, SyntaxError, MemoryError, RecursionError, TypeError):
            return None


def _date(value: Any) -> str | None:
    """``value`` as ``YYYY-MM-DD``: a date, the local day of a moment, or
    text holding either."""
    if isinstance(value, datetime):
        return dt_util.as_local(value).date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if (day := dt_util.parse_date(text)) is not None:
        return day.isoformat()
    try:
        moment = dt_util.parse_datetime(text)
    except ValueError:
        return None
    if moment is None:
        return None
    if moment.tzinfo is None:
        return moment.date().isoformat()
    return dt_util.as_local(moment).date().isoformat()


def _string(spec: InputSpec, value: Any) -> str | None:
    if isinstance(value, dict | list):
        return None
    if spec.enum:
        text = str(value).strip()
        return text if text in spec.enum else None
    match spec.format:
        case "date-time":
            return wire_timestamp(value)
        case "date":
            return _date(value)
        case "uri":
            return wire_url(value, spec.max_length or URL_MAX)
    text = str(value).strip()
    if spec.max_length is not None:
        text = text[: spec.max_length]
    if not text or (spec.min_length is not None and len(text) < spec.min_length):
        return None
    return text


def _number(spec: InputSpec, value: Any) -> int | float | None:
    number = finite_number(value.strip() if isinstance(value, str) else value)
    if number is None:
        return None
    if spec.minimum is not None:
        number = max(number, spec.minimum)
    if spec.maximum is not None:
        number = min(number, spec.maximum)
    if spec.type == "integer":
        number = round(number)
    number = wire_number(number)
    if spec.enum and number not in spec.enum:
        return None
    return number


def _array(spec: InputSpec, value: Any) -> list[Any] | None:
    items = _parsed(value)
    if isinstance(items, tuple):
        items = list(items)
    if not isinstance(items, list) or spec.items is None:
        return None
    out: list[Any] = []
    for item in items:
        if item is None and spec.items.nullable:
            out.append(None)
        elif (coerced := coerce(spec.items, item)) is not None:
            out.append(coerced)
    return out[: spec.max_items] if spec.max_items is not None else out


def _object(spec: InputSpec, value: Any) -> dict[str, Any] | None:
    raw = _parsed(value)
    if not isinstance(raw, dict):
        return None
    out: dict[str, Any] = {}
    for prop in spec.properties:
        if prop.name not in raw:
            continue
        if raw[prop.name] is None and prop.nullable:
            out[prop.name] = None
        elif (coerced := coerce(prop, raw[prop.name])) is not None:
            out[prop.name] = coerced
    if any(prop.needed and prop.name not in out for prop in spec.properties):
        return None
    return out


def coerce(spec: InputSpec, value: Any) -> Any:
    """``value`` as the input takes it, or ``None`` when it has nothing the
    input can use."""
    if value is None or (isinstance(value, str) and renders_to_nothing(value)):
        return None
    match spec.type:
        case "string":
            return _string(spec, value)
        case "number" | "integer":
            return _number(spec, value)
        case "boolean":
            return value if isinstance(value, bool) else as_bool(value)
        case "array":
            return _array(spec, value)
        case "object":
            return _object(spec, value)
    return None


def literal(spec: InputSpec, value: Any) -> Any:
    """A fixed value as the panel stores it, read as the input's value:
    an array or object is stored as JSON text."""
    if spec.type in ("array", "object") and isinstance(value, str):
        return _parsed(value)
    return value


def _fits(spec: InputSpec, value: Any) -> str | None:
    """Why a value does not fit the input exactly as it is, or ``None``.
    Checked like Aivi checks a push, so a stored value is never one it
    would refuse."""
    if value is None:
        return None if spec.nullable else "it can't be empty"
    match spec.type:
        case "string":
            if not isinstance(value, str):
                return "it must be text"
            if spec.enum and value not in spec.enum:
                return "it must be one of " + ", ".join(map(str, spec.enum))
            if spec.max_length is not None and len(value) > spec.max_length:
                return f"it must be at most {spec.max_length} characters"
            if spec.min_length is not None and len(value) < spec.min_length:
                return f"it must be at least {spec.min_length} characters"
            if spec.format in ("date-time", "date", "uri") and (
                _string(spec, value) is None
            ):
                return {
                    "date-time": "it must be a date and time",
                    "date": "it must be a date (YYYY-MM-DD)",
                    "uri": "it must be a URL",
                }[spec.format]
            return None
        case "number" | "integer":
            number = finite_number(value)
            if number is None:
                return "it must be a number"
            if spec.type == "integer" and number != round(number):
                return "it must be a whole number"
            if spec.minimum is not None and number < spec.minimum:
                return f"it must be at least {wire_number(spec.minimum)}"
            if spec.maximum is not None and number > spec.maximum:
                return f"it must be at most {wire_number(spec.maximum)}"
            if spec.enum and number not in spec.enum:
                return "it must be one of " + ", ".join(map(str, spec.enum))
            return None
        case "boolean":
            text = str(value).strip().lower()
            ok = isinstance(value, bool) or text in ("true", "false")
            return None if ok else "it must be true or false"
        case "array":
            if not isinstance(value, list) or spec.items is None:
                return "it must be a JSON list"
            if spec.max_items is not None and len(value) > spec.max_items:
                return f"it must have at most {spec.max_items} items"
            for index, item in enumerate(value):
                if (problem := _fits(spec.items, item)) is not None:
                    return f"item {index + 1}: {problem}"
            return None
        case "object":
            if not isinstance(value, dict):
                return "it must be a JSON object"
            known = {prop.name: prop for prop in spec.properties}
            if unknown := sorted(str(name) for name in set(value) - set(known)):
                return "it has no property " + ", ".join(unknown)
            for prop in spec.properties:
                if prop.name not in value:
                    if prop.needed:
                        return f"it needs {prop.name}"
                    continue
                if (problem := _fits(prop, value[prop.name])) is not None:
                    return f"{prop.name}: {problem}"
            return None
    return None


def literal_problem(spec: InputSpec, value: Any) -> str | None:
    """Why the fixed value stored for an input does not fit it, or
    ``None``. Nothing stored is no problem: whether a value is needed is
    the required rule's to say."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    read = literal(spec, value)
    if read is None and spec.type in ("array", "object"):
        return "it isn't valid JSON"
    return _fits(spec, read)
