"""A custom template version as a ``TemplateDef``, so the engine, the push
manager, the preview and the panel run it like a built-in template.

A binding of a custom template stores, beside its bindings, the
``CustomRecord`` of the version its widget or Live Activity pins: which
template and version, and the version's ``inputs`` and ``actions`` as the
template document has them. The binding runs from the record alone, with
no call to Aivi, so it starts with Home Assistant whatever Aivi answers.

Each input is one field, fed as ``nested`` says: one value slot stored
with the usual markers (``<name>``, ``<name>__entity``,
``<name>__attribute``, ``<name>__template``), an object property by
property, or an array built from a list of entities; what Home Assistant
reads is coerced to what the input takes (``coerce``). The content is the
values by input name, with no ``template`` key (``TemplateDef.tagged``),
plus the built-in ``tap_url``.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from functools import partial
from typing import Any, Final, override

from .. import sourcing
from ..blocks import RootFragment, Slotted, Url
from ..inputs import InputEvent
from ..sources import StateResolver
from ..sourcing import SlotUse, ValueSlot
from ..switchboard import PRESSED, TOGGLE_OFF, TOGGLE_ON
from ..templates.definition import FieldDef, TemplateDef
from . import nested
from .schema import AIVI_ICON, ActionSpec, InputSpec, parse_actions, parse_inputs

#: The template slug Aivi lists every custom widget and activity with.
CUSTOM_TEMPLATE: Final = "custom"

#: The subentry data key holding a custom binding's ``CustomRecord``.
CONF_CUSTOM: Final = "custom"

#: The input event types of a custom template that declares actions: a
#: press on its buttons and toggles, as on a switchboard's tiles.
PRESSES: Final = (InputEvent(TOGGLE_ON), InputEvent(TOGGLE_OFF), InputEvent(PRESSED))


@dataclass(frozen=True, slots=True)
class CustomRecord:
    """The version a custom binding feeds, as stored with the binding."""

    template_id: str
    version_id: str
    #: The template's name when the record was taken.
    name: str
    #: The version's number ("1.2"); ``None`` for a draft or when Aivi did
    #: not say.
    number: str | None
    #: The version's ``inputs`` and ``actions``, as its document has them.
    inputs: Mapping[str, Any] = field(default_factory=dict)
    actions: Mapping[str, Any] = field(default_factory=dict)
    #: The document's hash, when Aivi said it: a draft can change under
    #: the same version id.
    hash: str | None = None

    @classmethod
    def from_document(
        cls,
        document: Mapping[str, Any],
        *,
        template_id: str,
        version_id: str,
        name: str,
        number: str | None,
        hash: str | None = None,
    ) -> CustomRecord:
        """The record of a version from its template document: only its
        ``inputs`` and ``actions`` are kept (its assets, pictures and
        layout are the app's)."""
        inputs = document.get("inputs")
        actions = document.get("actions")
        return cls(
            template_id=template_id,
            version_id=version_id,
            name=name,
            number=number,
            inputs=inputs if isinstance(inputs, dict) else {},
            actions=actions if isinstance(actions, dict) else {},
            hash=hash,
        )

    @classmethod
    def parse(cls, raw: Any) -> CustomRecord | None:
        """A stored record, or ``None`` when it is not one."""
        if not isinstance(raw, Mapping):
            return None
        template_id, version_id = raw.get("template_id"), raw.get("version_id")
        name, number = raw.get("name"), raw.get("number")
        inputs, actions = raw.get("inputs", {}), raw.get("actions", {})
        digest = raw.get("hash")
        if not (
            isinstance(template_id, str)
            and template_id
            and isinstance(version_id, str)
            and version_id
            and isinstance(name, str)
            and (number is None or isinstance(number, str))
            and isinstance(inputs, Mapping)
            and isinstance(actions, Mapping)
        ):
            return None
        return cls(
            template_id,
            version_id,
            name,
            number,
            dict(inputs),
            dict(actions),
            digest if isinstance(digest, str) else None,
        )

    def as_stored(self) -> dict[str, Any]:
        stored = {
            "template_id": self.template_id,
            "version_id": self.version_id,
            "name": self.name,
            "number": self.number,
            "inputs": dict(self.inputs),
            "actions": dict(self.actions),
        }
        if self.hash is not None:
            stored["hash"] = self.hash
        return stored

    @property
    def key(self) -> str:
        """The version as read: its id, and its document's hash."""
        return f"{self.version_id}#{self.hash or ''}"

    def same_version(self, other: CustomRecord) -> bool:
        """Whether ``other`` is this version as it was read: the same id
        and, where both know it, the same document."""
        if self.version_id != other.version_id:
            return False
        return self.hash is None or other.hash is None or self.hash == other.hash

    @property
    def specs(self) -> tuple[InputSpec, ...]:
        return parse_inputs({"inputs": self.inputs})

    @property
    def action_specs(self) -> tuple[ActionSpec, ...]:
        return parse_actions({"actions": self.actions})


def record_of(data: Mapping[str, Any]) -> CustomRecord | None:
    """The record a binding's subentry data stores, or ``None``."""
    return CustomRecord.parse(data.get(CONF_CUSTOM))


class InputBlock(Slotted):
    """One input of a custom template: its value however it is fed
    (``nested``), or ``null`` for a required input that may be null and
    has nothing."""

    def __init__(self, spec: InputSpec) -> None:
        self.spec = spec
        self.slot = nested.slot_of(spec)

    @override
    def value_slots(self, key: str) -> tuple[ValueSlot, ...]:
        return (self.slot,)

    @override
    def slot_uses(self, key: str, data: dict[str, Any]) -> Iterator[SlotUse]:
        return nested.slot_uses(self.spec, key, data)

    def entities(self, key: str, data: dict[str, Any]) -> set[str]:
        """The entities its lists are built from."""
        return nested.entities(self.spec, key, data)

    def resolve(self, key: str, data: dict[str, Any], resolver: StateResolver) -> Any:
        value = nested.Resolution(data, resolver, explain=False).value(
            self.spec, key, f"/{nested.pointer_part(key)}"
        )
        if value is None and self.spec.required and self.spec.nullable:
            # A required input that may be null: null, not left out.
            return RootFragment({key: None})
        return value

    def explain(
        self, key: str, data: dict[str, Any], resolver: StateResolver
    ) -> list[nested.Issue]:
        """Why parts of its value are left out right now."""
        resolution = nested.Resolution(data, resolver, explain=True)
        resolution.value(self.spec, key, f"/{nested.pointer_part(key)}")
        return resolution.issues

    def describe(self) -> dict[str, Any]:
        """The field as the panel builds its control (``describe_input``),
        but its key and slots, which the metadata adds."""
        described = describe_input(self.spec, self.spec.name)
        for key in ("key", "required", "slots"):
            described.pop(key, None)
        return described


def label_of(name: str) -> str:
    """An input's name as a label: ``line_color`` reads "Line color"."""
    words = name.replace("_", " ").strip()
    return (words[:1].upper() + words[1:]) or name


def _control(spec: InputSpec) -> dict[str, Any]:
    """The control a value of the input is typed in."""
    if spec.type == "boolean":
        return {"kind": "enum", "options": ["true", "false"]}
    if spec.type in ("number", "integer"):
        return {"kind": "number_literal"}
    if spec.type == "string" and spec.enum:
        return {"kind": "enum", "options": [str(o) for o in spec.enum]}
    if spec.format == AIVI_ICON:
        return {"kind": "icon"}
    if spec.type in ("array", "object") and not spec.leaf:
        return {"kind": spec.type, "template": True}
    return {"kind": "text", "template": True}


def _item_meta(spec: InputSpec) -> dict[str, Any]:
    """An array's items as the panel maps entities onto them: their
    schema, and each property's (object items)."""
    meta: dict[str, Any] = {**_control(spec), "input": input_meta(spec)}
    if not spec.leaf:
        meta["properties"] = [
            {
                "name": prop.name,
                "label": label_of(prop.name),
                "required": prop.needed,
                **_control(prop),
                "input": input_meta(prop),
                **({"hint": prop.description} if prop.description else {}),
            }
            for prop in spec.properties
        ]
    return meta


def describe_input(spec: InputSpec, address: str) -> dict[str, Any]:
    """An input (or a property, at its address) as the panel builds its
    row: its control, label, hint and schema, its slot, and how else it
    can be fed (``modes``: by property, or item by item or from entities,
    then as one value). A list's ``element`` is the row of one of its
    fixed items, at ``<address>.*``."""
    described: dict[str, Any] = {
        "key": address,
        "label": label_of(spec.name),
        "required": spec.needed,
        **_control(spec),
        "input": input_meta(spec),
        "slots": {"": sourcing.describe(nested.slot_of(spec))},
    }
    if spec.description:
        described["hint"] = spec.description
    if spec.splittable:
        described["modes"] = [nested.PROPERTIES, "value"]
        described["properties"] = [
            describe_input(prop, nested.child(address, prop.name))
            for prop in nested.properties_of(spec)
        ]
    elif spec.listable and spec.items is not None:
        # A short list is a few things set up one by one (two cars); a
        # longer one follows whatever entities there are (parcels).
        described["modes"] = (
            [nested.ITEMS, nested.ENTITIES, "value"]
            if fixed_items_first(spec)
            else [nested.ENTITIES, nested.ITEMS, "value"]
        )
        described["item"] = _item_meta(spec.items)
        described["element"] = {
            **describe_input(spec.items, nested.child(address, ITEM_PLACEHOLDER)),
            "label": singular(label_of(spec.name)),
        }
    return described


#: The index in ``element``'s addresses the panel puts each item's in
#: place of (``cars.*.name`` for ``cars.0.name``).
ITEM_PLACEHOLDER: Final = "*"

#: The most items a list may hold to be set up item by item first.
FIXED_ITEMS_MAX: Final = 4


def fixed_items_first(spec: InputSpec) -> bool:
    """Whether a list's form starts with fixed items, each set up on its
    own, rather than one item per entity: a list of at most
    ``FIXED_ITEMS_MAX`` items."""
    return spec.max_items is not None and 0 < spec.max_items <= FIXED_ITEMS_MAX


def singular(label: str) -> str:
    """A list's label for one of its items, simply: "Cars" reads "Car",
    "Batteries" "Battery", "Boxes" "Box"; "Item" when it can't tell."""
    lower = label.lower()
    if lower.endswith("ies") and len(label) > 4:
        return label[:-3] + "y"
    if lower.endswith(("ses", "xes", "zes", "ches", "shes")):
        return label[:-2]
    if lower.endswith("s") and not lower.endswith("ss") and len(label) > 2:
        return label[:-1]
    return "Item"


def input_meta(spec: InputSpec) -> dict[str, Any]:
    """What the panel shows of an input's schema beside its control."""
    meta: dict[str, Any] = {"type": spec.type, "nullable": spec.nullable}
    for key, value in (
        ("format", spec.format),
        ("unit", spec.unit),
        ("minimum", spec.minimum),
        ("maximum", spec.maximum),
        ("min_length", spec.min_length),
        ("max_length", spec.max_length),
        ("min_items", spec.min_items),
        ("max_items", spec.max_items),
    ):
        if value is not None:
            meta[key] = value
    return meta


def _save_problem(specs: tuple[InputSpec, ...], bindings: dict[str, Any]) -> str | None:
    """Why a save of a custom binding is refused: a fixed value that does
    not fit its input, a property an object fed by its properties can't
    do without, or a list's read that reads nothing."""
    for spec in specs:
        problem = nested.save_problem(spec, spec.name, bindings, spec.name)
        if problem is not None:
            return problem
    return None


def _explain(
    blocks: tuple[InputBlock, ...], bindings: dict[str, Any], resolver: StateResolver
) -> list[dict[str, str]]:
    """What the preview says is left out of the values right now."""
    return [
        issue.as_dict()
        for block in blocks
        for issue in block.explain(block.spec.name, bindings, resolver)
    ]


def custom_template(record: CustomRecord) -> TemplateDef:
    """The ``TemplateDef`` a binding of ``record``'s version runs: a field
    per input, then the tap URL."""
    specs = record.specs
    blocks = tuple(InputBlock(spec) for spec in specs)
    fields = tuple(
        FieldDef(key=block.spec.name, block=block, required=block.spec.needed)
        for block in blocks
    )
    return TemplateDef(
        slug=CUSTOM_TEMPLATE,
        fields=(*fields, FieldDef(key="tap_url", block=Url(), advanced=True)),
        tagged=False,
        inputs=PRESSES if record.action_specs else (),
        save_problem=partial(_save_problem, specs),
        explain=partial(_explain, blocks),
    )
