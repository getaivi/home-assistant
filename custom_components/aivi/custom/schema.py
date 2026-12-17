"""A custom template's ``inputs`` and ``actions``, read from its template
document.

``inputs`` is a JSON Schema restricted to a small subset (the custom
template reference, "Inputs"): a root object whose properties are the
values a sender pushes, by name. Each property becomes an ``InputSpec``;
array items and object properties nest the same way. Anything outside the
subset is ignored rather than refused: Aivi has already checked the
document, and a keyword a later spec adds must not stop an older
integration from feeding the inputs it understands.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Final

#: The input types of the subset.
TYPES: Final = ("string", "number", "integer", "boolean", "array", "object")

#: Names no input may have: a push's ``content`` uses them for itself.
RESERVED: Final = frozenset({"template", "tap_url"})

#: The action kinds a template may declare.
ACTION_KINDS: Final = ("button", "toggle")

#: The Aivi formats of an object input: an icon (an SF Symbol name, or its
#: object) and a value (text, or its object), as built-in templates take
#: them.
AIVI_ICON: Final = "aivi-icon"
AIVI_VALUE: Final = "aivi-value"


def addressable(name: str) -> bool:
    """Whether a nested property's name can be part of a binding address
    (``trip.from``, ``trip.from__entity``): any name but one holding the
    address's own separators. Such a property is fed with its object."""
    return bool(name) and "." not in name and "__" not in name


def label_of(name: str) -> str:
    """An input's name as a label: ``line_color`` reads "Line color"."""
    words = name.replace("_", " ").strip()
    return (words[:1].upper() + words[1:]) or name


def singular(label: str) -> str:
    """A list's label for one of its items, simply: "Cars" reads "Car",
    "Batteries" "Battery", "Boxes" "Box", "Doses" "Dose"; "Item" when it
    can't tell."""
    lower = label.lower()
    if lower.endswith("ies") and len(label) > 4:
        return label[:-3] + "y"
    if lower.endswith(("sses", "xes", "zes", "ches", "shes")):
        return label[:-2]
    if lower.endswith("s") and not lower.endswith("ss") and len(label) > 2:
        return label[:-1]
    return "Item"


@dataclass(frozen=True, slots=True)
class InputSpec:
    """One input (or an array's items, or an object's property)."""

    type: str
    name: str = ""
    nullable: bool = False
    required: bool = False
    has_default: bool = False
    description: str | None = None
    unit: str | None = None
    enum: tuple[Any, ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    min_length: int | None = None
    max_length: int | None = None
    min_items: int | None = None
    max_items: int | None = None
    format: str | None = None
    renamed_from: tuple[str, ...] = ()
    items: InputSpec | None = None
    properties: tuple[InputSpec, ...] = ()

    @property
    def leaf(self) -> bool:
        """Whether the input holds one value: a scalar, or an Aivi icon
        or value (one text, or its object)."""
        return self.type not in ("array", "object") or self.format in (
            AIVI_ICON,
            AIVI_VALUE,
        )

    @property
    def splittable(self) -> bool:
        """Whether an object input can be fed property by property: it
        has properties, and each one it can't be fed without has an
        address."""
        return (
            self.type == "object"
            and not self.leaf
            and any(addressable(prop.name) for prop in self.properties)
            and all(addressable(prop.name) for prop in self.properties if prop.needed)
        )

    @property
    def listable(self) -> bool:
        """Whether an array input can be set up item by item: it has an
        item schema (one value, an object, or a list of its own)."""
        return self.type == "array" and self.items is not None

    @property
    def needed(self) -> bool:
        """Whether a push must carry a value of its own: required, with
        no default to fall back on, and not one that may be null (the
        integration sends null when it has nothing)."""
        return self.required and not self.has_default and not self.nullable


@dataclass(frozen=True, slots=True)
class ActionSpec:
    """One declared action and its kind (``button`` or ``toggle``)."""

    name: str
    kind: str


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _count(value: Any) -> int | None:
    number = _number(value)
    return int(number) if number is not None and number >= 0 else None


def _type_of(schema: dict[str, Any]) -> tuple[str, bool] | None:
    """The schema's type and whether it may be null: ``"T"`` or
    ``["T", "null"]``; ``None`` for anything else."""
    declared = schema.get("type")
    if isinstance(declared, str):
        return (declared, False) if declared in TYPES else None
    if isinstance(declared, list) and len(declared) == 2 and "null" in declared:
        other = str(next(t for t in declared if t != "null"))
        return (other, True) if other in TYPES else None
    return None


def parse_spec(
    schema: Any, name: str = "", *, required: bool = False
) -> InputSpec | None:
    """One schema of the subset as an ``InputSpec``; ``None`` when it is
    not one this version can feed (no type it knows)."""
    if not isinstance(schema, dict) or (typed := _type_of(schema)) is None:
        return None
    kind, nullable = typed
    items = parse_spec(schema.get("items")) if kind == "array" else None
    if kind == "array" and items is None:
        return None
    fmt = schema.get("format")
    # An Aivi icon or value has no properties of its own.
    properties = (
        parse_properties(schema)
        if kind == "object" and fmt not in (AIVI_ICON, AIVI_VALUE)
        else ()
    )
    enum = schema.get("enum")
    renamed = schema.get("x-renamed-from")
    description = schema.get("description")
    unit = schema.get("x-unit")
    return InputSpec(
        type=kind,
        name=name,
        nullable=nullable,
        required=required,
        has_default="default" in schema,
        description=description if isinstance(description, str) else None,
        unit=unit if isinstance(unit, str) else None,
        enum=tuple(enum) if isinstance(enum, list) else (),
        minimum=_number(schema.get("minimum")),
        maximum=_number(schema.get("maximum")),
        min_length=_count(schema.get("minLength")),
        max_length=_count(schema.get("maxLength")),
        min_items=_count(schema.get("minItems")),
        max_items=_count(schema.get("maxItems")),
        format=fmt if isinstance(fmt, str) else None,
        # One former name, or a list of them.
        renamed_from=(renamed,)
        if isinstance(renamed, str)
        else tuple(r for r in renamed if isinstance(r, str))
        if isinstance(renamed, list)
        else (),
        items=items,
        properties=properties,
    )


def parse_properties(schema: dict[str, Any]) -> tuple[InputSpec, ...]:
    """An object schema's properties, in the order the template lists
    them; those this version can't feed are left out."""
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return ()
    required = schema.get("required")
    needed = set(required) if isinstance(required, list) else set()
    specs = (
        parse_spec(sub, str(name), required=name in needed)
        for name, sub in properties.items()
    )
    return tuple(spec for spec in specs if spec is not None)


def parse_inputs(document: dict[str, Any]) -> tuple[InputSpec, ...]:
    """The inputs of a template document, root properties only. A name
    that is reserved, or that would clash with the binding's markers
    (``__``), is left out."""
    inputs = document.get("inputs")
    if not isinstance(inputs, dict):
        return ()
    return tuple(
        spec
        for spec in parse_properties(inputs)
        if spec.name not in RESERVED and "__" not in spec.name and spec.name
    )


def parse_actions(document: dict[str, Any]) -> tuple[ActionSpec, ...]:
    """The actions a template document declares, by name."""
    actions = document.get("actions")
    if not isinstance(actions, dict):
        return ()
    return tuple(
        ActionSpec(name=str(name), kind=str(action["kind"]))
        for name, action in actions.items()
        if isinstance(action, dict) and action.get("kind") in ACTION_KINDS
    )
