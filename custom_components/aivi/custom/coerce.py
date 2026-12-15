"""Values for a custom template's inputs: what Home Assistant reads,
brought to what the input takes, and the check a fixed value passes
before it is stored.

``coerce`` is lenient, as every slot's coercer is: a reading is clamped or
cut to fit where that keeps its meaning (a number to the input's bounds,
text to its ``maxLength``, a list to its ``maxItems``) and is nothing
otherwise, so the slot falls back and a push is never refused for a
reading. ``problem`` is strict: it says why a value does not fit its
input exactly as it is, as Aivi checks a push (the custom template
reference, "Checking values"); a value typed into the panel must pass it,
and the preview names what a reading leaves out with it.
"""

from __future__ import annotations

import ast
import json
import math
import re
from datetime import date, datetime
from typing import Any, Final

from homeassistant.util import dt as dt_util

from ..blocks import COLORS, FORMATTERS
from ..sources import renders_to_nothing
from ..values import as_bool, finite_number, wire_number, wire_timestamp, wire_url
from .schema import AIVI_ICON, AIVI_VALUE, InputSpec

#: A ``uri`` input takes at most this many characters, whatever its
#: ``maxLength`` says.
URL_MAX: Final = 256

#: The longest a string input is without a ``maxLength`` of its own.
TEXT_MAX: Final = 4096

#: An SF Symbol name (``aivi-icon``) and the text of an Aivi value
#: (``aivi-value``) at their longest.
ICON_MAX: Final = 64
VALUE_MAX: Final = 128

#: The largest whole number an ``integer`` input takes.
INTEGER_MAX: Final = 2**53

#: The longest text read as JSON for an array or object input: Aivi
#: takes at most 65,536 bytes of values.
JSON_MAX: Final = 65_536

#: Characters Aivi refuses in pushed strings: controls (but tab and line
#: breaks), line and paragraph separators, bidirectional controls,
#: interlinear annotations, tags and noncharacters.
_FORBIDDEN: Final = re.compile(
    "[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f  ‪-‮⁦-⁯￹-￻﷐-﷯￾￿\U000e0000-\U000e007f]"
)


def _clean(text: str) -> str:
    """Text without the characters Aivi refuses."""
    return _FORBIDDEN.sub("", text)


def parsed(value: Any) -> Any:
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


def _text(value: Any, limit: int) -> str | None:
    """Scalar ``value`` as text Aivi takes, cut to ``limit``; ``None``
    for a list, an object or nothing."""
    if isinstance(value, dict | list | tuple) or value is None:
        return None
    text = _clean(str(value)).strip()[:limit]
    return text or None


def _string(spec: InputSpec, value: Any) -> str | None:
    if isinstance(value, dict | list | tuple):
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
            return wire_url(value, min(spec.max_length or URL_MAX, URL_MAX))
    text = _text(value, spec.max_length or TEXT_MAX)
    if text is None or (spec.min_length is not None and len(text) < spec.min_length):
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
        if abs(number) > INTEGER_MAX:
            return None
    number = wire_number(number)
    if spec.enum and number not in spec.enum:
        return None
    return number


def _icon(value: Any) -> str | None:
    """An ``aivi-icon`` input as an SF Symbol name: the text, or an icon
    object's ``name``."""
    if isinstance(value, dict):
        value = value.get("name")
    return _text(value, ICON_MAX)


def _aivi_value(value: Any) -> str | dict[str, Any] | None:
    """An ``aivi-value`` input: its text, or a value object with its
    valid members (a formatter only over a moment)."""
    if not isinstance(value, dict):
        return _text(value, VALUE_MAX)
    text = _text(value.get("value"), VALUE_MAX)
    if text is None:
        return None
    out: dict[str, Any] = {"value": text}
    color = value.get("text_color", value.get("textColor"))
    if color in COLORS:
        out["text_color"] = color
    formatter = value.get("formatter")
    if formatter in FORMATTERS:
        moment = wire_timestamp(text)
        if moment is None:
            return None
        out["value"] = moment
        out["formatter"] = formatter
    return out


def _array(spec: InputSpec, value: Any) -> list[Any] | None:
    items = parsed(value)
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


def complete(spec: InputSpec, values: dict[str, Any]) -> dict[str, Any] | None:
    """An object's coerced properties as Aivi takes them: a required
    property that may be null and has nothing is null (absent would be
    refused); ``None`` when one that may not be null has nothing."""
    out = dict(values)
    for prop in spec.properties:
        if prop.name in out:
            continue
        if prop.needed:
            return None
        if prop.required and prop.nullable:
            out[prop.name] = None
    return out


def _object(spec: InputSpec, value: Any) -> Any:
    if spec.format == AIVI_ICON:
        return _icon(value)
    if spec.format == AIVI_VALUE:
        return _aivi_value(value)
    raw = parsed(value)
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
    return complete(spec, out)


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
    an array or object is stored as JSON text (an Aivi icon or value as
    its text, unless the text is a JSON object)."""
    if spec.type == "array" and isinstance(value, str):
        return parsed(value)
    if spec.type == "object" and isinstance(value, str):
        if spec.format in (AIVI_ICON, AIVI_VALUE):
            read = parsed(value) if value.strip().startswith("{") else None
            return read if isinstance(read, dict) else value
        return parsed(value)
    return value


def _string_problem(spec: InputSpec, value: Any) -> str | None:
    if not isinstance(value, str):
        return "it must be text"
    if _FORBIDDEN.search(value):
        return "it has a character Aivi doesn't take"
    if spec.enum and value not in spec.enum:
        return "it must be one of " + ", ".join(map(str, spec.enum))
    limit = URL_MAX if spec.format == "uri" else spec.max_length or TEXT_MAX
    if len(value) > limit:
        return f"it must be at most {limit} characters"
    if spec.min_length is not None and len(value) < spec.min_length:
        return f"it must be at least {spec.min_length} characters"
    if spec.format in ("date-time", "date", "uri") and _string(spec, value) is None:
        return {
            "date-time": "it must be a date and time",
            "date": "it must be a date (YYYY-MM-DD)",
            "uri": "it must be a URL",
        }[spec.format]
    return None


def _number_problem(spec: InputSpec, value: Any) -> str | None:
    if isinstance(value, bool):
        return "it must be a number"
    number = finite_number(value)
    if number is None:
        return "it must be a number"
    if spec.type == "integer" and (
        number != math.floor(number) or abs(number) > INTEGER_MAX
    ):
        return "it must be a whole number"
    if spec.minimum is not None and number < spec.minimum:
        return f"it must be at least {wire_number(spec.minimum)}"
    if spec.maximum is not None and number > spec.maximum:
        return f"it must be at most {wire_number(spec.maximum)}"
    if spec.enum and number not in spec.enum:
        return "it must be one of " + ", ".join(map(str, spec.enum))
    return None


def _format_problem(spec: InputSpec, value: Any) -> str | None:
    """An ``aivi-icon`` or ``aivi-value`` input: text, or its object."""
    main, limit = (
        ("name", ICON_MAX) if spec.format == AIVI_ICON else ("value", VALUE_MAX)
    )
    text = value.get(main) if isinstance(value, dict) else value
    if not isinstance(text, str):
        return f"it needs {main}" if isinstance(value, dict) else "it must be text"
    if not text.strip():
        return "it can't be empty"
    if len(text) > limit:
        return f"it must be at most {limit} characters"
    if _FORBIDDEN.search(text):
        return "it has a character Aivi doesn't take"
    return None


def problem(spec: InputSpec, value: Any) -> str | None:
    """Why a value does not fit the input exactly as it is, or ``None``.
    Checked like Aivi checks a push, so a stored value is never one it
    would refuse."""
    if value is None:
        return None if spec.nullable else "it can't be empty"
    match spec.type:
        case "string":
            return _string_problem(spec, value)
        case "number" | "integer":
            return _number_problem(spec, value)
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
                if (found := problem(spec.items, item)) is not None:
                    return f"item {index + 1}: {found}"
            return None
        case "object":
            if spec.format in (AIVI_ICON, AIVI_VALUE):
                return _format_problem(spec, value)
            if not isinstance(value, dict):
                return "it must be a JSON object"
            known = {prop.name: prop for prop in spec.properties}
            if unknown := sorted(str(name) for name in set(value) - set(known)):
                return "it has no property " + ", ".join(unknown)
            for prop in spec.properties:
                if prop.name not in value:
                    if prop.required:
                        return f"it needs {prop.name}"
                    continue
                if (found := problem(prop, value[prop.name])) is not None:
                    return f"{prop.name}: {found}"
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
    return problem(spec, read)
