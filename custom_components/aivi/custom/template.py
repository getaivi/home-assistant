"""A custom template version as a ``TemplateDef``, so the engine, the push
manager, the preview and the panel run it like a built-in template.

A binding of a custom template stores, beside its bindings, the
``CustomRecord`` of the version its widget or Live Activity pins: which
template and version, and the version's ``inputs`` and ``actions`` as the
template document has them. The binding runs from the record alone, with
no call to Aivi, so it starts with Home Assistant whatever Aivi answers.

Each input is one field with one value slot, stored with the usual markers
(``<name>``, ``<name>__entity``, ``<name>__attribute``,
``<name>__template``): a fixed value, or one read from Home Assistant and
coerced to what the input takes (``coerce``). The content is the values by
input name, with no ``template`` key (``TemplateDef.tagged``), plus the
built-in ``tap_url``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import partial
from typing import Any, Final, override

from ..blocks import RootFragment, Slotted, Url
from ..inputs import InputEvent
from ..sources import StateResolver
from ..sourcing import Bare, ValueSlot
from ..switchboard import PRESSED, TOGGLE_OFF, TOGGLE_ON
from ..templates.definition import FieldDef, TemplateDef
from ..values import SlotKind
from .coerce import coerce, literal, literal_problem
from .schema import ActionSpec, InputSpec, parse_actions, parse_inputs

#: The template slug Aivi lists every custom widget and activity with.
CUSTOM_TEMPLATE: Final = "custom"

#: The subentry data key holding a custom binding's ``CustomRecord``.
CONF_CUSTOM: Final = "custom"

#: The input event types of a custom template that declares actions: a
#: press on its buttons and toggles, as on a switchboard's tiles.
PRESSES: Final = (InputEvent(TOGGLE_ON), InputEvent(TOGGLE_OFF), InputEvent(PRESSED))

#: Sources by input type: an array or an object comes whole from an
#: attribute or a template, never from an entity's state (always text).
_WHOLE_SOURCES: Final = ("attribute", "template")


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

    @classmethod
    def from_document(
        cls,
        document: Mapping[str, Any],
        *,
        template_id: str,
        version_id: str,
        name: str,
        number: str | None,
    ) -> CustomRecord:
        inputs = document.get("inputs")
        actions = document.get("actions")
        return cls(
            template_id=template_id,
            version_id=version_id,
            name=name,
            number=number,
            inputs=inputs if isinstance(inputs, dict) else {},
            actions=actions if isinstance(actions, dict) else {},
        )

    @classmethod
    def parse(cls, raw: Any) -> CustomRecord | None:
        """A stored record, or ``None`` when it is not one."""
        if not isinstance(raw, Mapping):
            return None
        template_id, version_id = raw.get("template_id"), raw.get("version_id")
        name, number = raw.get("name"), raw.get("number")
        inputs, actions = raw.get("inputs", {}), raw.get("actions", {})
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
        return cls(template_id, version_id, name, number, dict(inputs), dict(actions))

    def as_stored(self) -> dict[str, Any]:
        return {
            "template_id": self.template_id,
            "version_id": self.version_id,
            "name": self.name,
            "number": self.number,
            "inputs": dict(self.inputs),
            "actions": dict(self.actions),
        }

    @property
    def specs(self) -> tuple[InputSpec, ...]:
        return parse_inputs({"inputs": self.inputs})

    @property
    def action_specs(self) -> tuple[ActionSpec, ...]:
        return parse_actions({"actions": self.actions})


def record_of(data: Mapping[str, Any]) -> CustomRecord | None:
    """The record a binding's subentry data stores, or ``None``."""
    return CustomRecord.parse(data.get(CONF_CUSTOM))


@dataclass(frozen=True, slots=True)
class InputSlot(ValueSlot):
    """An input's one value slot: coerced by its schema."""

    spec: InputSpec = field(default_factory=lambda: InputSpec("string"))

    @override
    def literal(self, key: str, data: dict[str, Any]) -> Any:
        return literal(self.spec, data.get(self.address(key)))

    @override
    def coerce(self, value: Any) -> Any:
        return coerce(self.spec, value)


def _slot_kind(spec: InputSpec) -> SlotKind:
    """What the slot holds, for the panel and for how an entity's state
    is read: text is read as Home Assistant words it, everything else as
    the raw state (an option of an enum, a number, a moment)."""
    if spec.type in ("number", "integer"):
        return SlotKind.NUMBER
    if spec.type == "boolean":
        return SlotKind.BOOL
    if spec.type != "string":
        return SlotKind.TEXT
    if spec.enum:
        return SlotKind.ENUM
    return {
        "date-time": SlotKind.TIMESTAMP,
        "date": SlotKind.TIMESTAMP,
        "uri": SlotKind.URL,
        "aivi-icon": SlotKind.ICON,
    }.get(spec.format or "", SlotKind.TEXT)


class InputBlock(Slotted):
    """One input of a custom template: its value, or ``null`` for a
    required input that may be null and has nothing."""

    def __init__(self, spec: InputSpec) -> None:
        self.spec = spec
        whole = spec.type in ("array", "object")
        self.slot = InputSlot(
            kind=_slot_kind(spec),
            bare=Bare.LITERAL,
            options=tuple(str(o) for o in spec.enum) if spec.type == "string" else (),
            sources=_WHOLE_SOURCES if whole else ("entity", "attribute", "template"),
            spec=spec,
        )

    @override
    def value_slots(self, key: str) -> tuple[ValueSlot, ...]:
        return (self.slot,)

    def resolve(self, key: str, data: dict[str, Any], resolver: StateResolver) -> Any:
        value = self.slot.resolve(key, data, resolver)
        if value is None and self.spec.required and self.spec.nullable:
            # A required input that may be null: null, not left out.
            return RootFragment({key: None})
        return value

    def describe(self) -> dict[str, Any]:
        """The field as the panel builds its control: the control kind,
        and what the input says of itself."""
        spec = self.spec
        described: dict[str, Any]
        if spec.type == "boolean":
            described = {"kind": "enum", "options": ["true", "false"]}
        elif spec.type in ("number", "integer"):
            described = {"kind": "number_literal"}
        elif spec.type == "string" and spec.enum:
            described = {"kind": "enum", "options": [str(o) for o in spec.enum]}
        elif spec.type == "string" and spec.format == "aivi-icon":
            described = {"kind": "icon"}
        else:
            described = {"kind": "text", "template": True}
        described["input"] = _input_meta(spec)
        if spec.description:
            described["hint"] = spec.description
        return described


def _input_meta(spec: InputSpec) -> dict[str, Any]:
    """What the panel shows of an input's schema beside its control."""
    meta: dict[str, Any] = {"type": spec.type, "nullable": spec.nullable}
    for key, value in (
        ("format", spec.format),
        ("unit", spec.unit),
        ("minimum", spec.minimum),
        ("maximum", spec.maximum),
        ("min_length", spec.min_length),
        ("max_length", spec.max_length),
        ("max_items", spec.max_items),
    ):
        if value is not None:
            meta[key] = value
    return meta


def _save_problem(specs: tuple[InputSpec, ...], bindings: dict[str, Any]) -> str | None:
    """Why a save of a custom binding is refused: a fixed value that does
    not fit its input."""
    for spec in specs:
        if (problem := literal_problem(spec, bindings.get(spec.name))) is not None:
            return f"The value of {spec.name} doesn't fit the template: {problem}"
    return None


def custom_template(record: CustomRecord) -> TemplateDef:
    """The ``TemplateDef`` a binding of ``record``'s version runs: a field
    per input, then the tap URL."""
    specs = record.specs
    fields = tuple(
        FieldDef(key=spec.name, block=InputBlock(spec), required=spec.needed)
        for spec in specs
    )
    return TemplateDef(
        slug=CUSTOM_TEMPLATE,
        fields=(*fields, FieldDef(key="tap_url", block=Url(), advanced=True)),
        tagged=False,
        inputs=PRESSES if record.action_specs else (),
        save_problem=partial(_save_problem, specs),
    )
