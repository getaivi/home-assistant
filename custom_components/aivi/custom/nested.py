"""How an input is fed: one value, an object property by property, or an
array item by item, and the problems each way can have.

Every input has an **address** in the binding: its name at the top level,
``<object>.<property>`` below it (``trip.from``, ``trip.leg.to``). An
address takes the usual markers (``trip.from``, ``trip.from__entity``,
``trip.from__attribute``, ``trip.from__template``), so a property is a
value slot like any field, with its own source and feedback. What feeds
an object or an array is ``<address>__mode``:

- absent: **one value**, the input's own slot (JSON text, an attribute
  or a template giving the whole object or list);
- ``"properties"``: an object built from its properties, each at its own
  address, recursively;
- ``"items"``: an array of a fixed number of items,
  ``<address>__count`` (cut to ``maxItems``), each an input of its own at
  ``<address>.<index>`` (``cars.0``, ``cars.0.name__entity``), fed every
  way an input is, recursively (a list in an item has items of its own:
  ``stops.0.legs.1.line``).

Any other ``__mode`` is refused on save ("set it up again"): a binding
from a build that offered another way.

The rule of every slot holds: a reading that does not fit is left out,
never pushed. An object that misses a property it can't be sent without is
left out; an item that does is dropped from its list. ``resolve`` can say
why, as ``Issue`` entries the panel shows (``explain``).
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, Final, override

from ..sources import StateResolver
from ..sourcing import Bare, SlotUse, ValueSlot, read_source
from ..values import SlotKind
from .coerce import coerce, complete, literal, literal_problem, parsed, problem
from .schema import AIVI_ICON, InputSpec, addressable, label_of, singular

#: ``<address>__mode``: how an object or an array is fed.
MODE: Final = "mode"
PROPERTIES: Final = "properties"
ITEMS: Final = "items"
#: ``<address>__count``: how many items an array of fixed items has.
COUNT: Final = "count"
#: Every marker an address may carry, for telling an address from its
#: markers.
MARKERS: Final = (
    "entity",
    "attribute",
    "template",
    "watched",
    "bands",
    MODE,
    COUNT,
)

#: The most dropped items one input explains; the rest are counted.
EXPLAINED: Final = 3


def child(address: str, name: str) -> str:
    """The address of a property of the object at ``address``."""
    return f"{address}.{name}"


def marker(address: str, name: str) -> str:
    return f"{address}__{name}"


def top_name(key: str) -> str:
    """The input a stored key belongs to: ``trip`` for ``trip``,
    ``trip__mode`` and ``trip.from__entity``."""
    head = key.split(".", 1)[0]
    for name in MARKERS:
        if head.endswith(f"__{name}"):
            return head[: -len(name) - 2]
    return head


def pointer_part(name: str) -> str:
    """A name as one part of a JSON Pointer."""
    return name.replace("~", "~0").replace("/", "~1")


def mode_of(spec: InputSpec, address: str, data: dict[str, Any]) -> str | None:
    """How the input at ``address`` is fed: ``PROPERTIES``, ``ITEMS``, or
    ``None`` for one value."""
    mode = data.get(marker(address, MODE))
    if mode == PROPERTIES and spec.splittable:
        return PROPERTIES
    if mode == ITEMS and spec.listable:
        return ITEMS
    return None


def item_count(spec: InputSpec, address: str, data: dict[str, Any]) -> int:
    """How many fixed items the array at ``address`` has, cut to its
    ``maxItems``."""
    raw = data.get(marker(address, COUNT))
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        return 0
    return raw if spec.max_items is None else min(raw, spec.max_items)


def item_addresses(spec: InputSpec, address: str, data: dict[str, Any]) -> list[str]:
    """The addresses of an array's fixed items, in order."""
    return [child(address, str(i)) for i in range(item_count(spec, address, data))]


def properties_of(spec: InputSpec) -> tuple[InputSpec, ...]:
    """The properties of an object fed one by one: those with an
    address."""
    return tuple(prop for prop in spec.properties if addressable(prop.name))


# The slot of one value -----------------------------------------------------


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


#: Sources by input type: an array or an object comes whole from an
#: attribute or a template, never from an entity's state (always text).
_WHOLE_SOURCES: Final = ("attribute", "template")
_LEAF_SOURCES: Final = ("entity", "attribute", "template")


def slot_kind(spec: InputSpec) -> SlotKind:
    """What the slot holds, for the panel and for how an entity's state
    is read: text is read as Home Assistant words it, everything else as
    the raw state (an option of an enum, a number, a moment)."""
    if spec.type in ("number", "integer"):
        return SlotKind.NUMBER
    if spec.type == "boolean":
        return SlotKind.BOOL
    if spec.format == AIVI_ICON:
        return SlotKind.ICON
    if spec.type != "string":
        return SlotKind.TEXT
    if spec.enum:
        return SlotKind.ENUM
    return {
        "date-time": SlotKind.TIMESTAMP,
        "date": SlotKind.TIMESTAMP,
        "uri": SlotKind.URL,
    }.get(spec.format or "", SlotKind.TEXT)


def slot_of(spec: InputSpec) -> InputSlot:
    """The slot an input's one value is stored in."""
    return InputSlot(
        kind=slot_kind(spec),
        bare=Bare.LITERAL,
        options=tuple(str(o) for o in spec.enum) if spec.type == "string" else (),
        sources=_LEAF_SOURCES if spec.leaf else _WHOLE_SOURCES,
        spec=spec,
    )


# Whether an input is bound -------------------------------------------------


def _has_fixed(value: Any) -> bool:
    return value is not None and not (isinstance(value, str) and not value.strip())


def bound(spec: InputSpec, address: str, data: dict[str, Any]) -> bool:
    """Whether the binding gives the input a value of its own: a source
    or a fixed value; an object fed by its properties every property it
    can't be sent without, and some; an array item by item some item."""
    match mode_of(spec, address, data):
        case "properties":
            props = properties_of(spec)
            return all(
                bound(prop, child(address, prop.name), data)
                for prop in props
                if prop.needed
            ) and any(bound(prop, child(address, prop.name), data) for prop in props)
        case "items":
            items = spec.items
            return items is not None and any(
                bound(items, where, data)
                for where in item_addresses(spec, address, data)
            )
    if read_source(address, data) is not None:
        return True
    return _has_fixed(data.get(address))


# Resolving -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Issue:
    """Why a value is left out, for the panel: ``pointer`` into the
    values, and ``address``, the field or property it is shown under."""

    pointer: str
    address: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {
            "pointer": self.pointer,
            "address": self.address,
            "message": self.message,
        }


class Resolution:
    """One resolve of an input, collecting ``Issue``s when asked to."""

    def __init__(
        self, data: dict[str, Any], resolver: StateResolver, *, explain: bool
    ) -> None:
        self.data = data
        self.resolver = resolver
        self.explain = explain
        self.issues: list[Issue] = []

    def note(self, pointer: str, address: str, message: str) -> None:
        if self.explain:
            self.issues.append(Issue(pointer, address, message))

    def value(self, spec: InputSpec, address: str, pointer: str) -> Any:
        """The input's value, or ``None`` when it has none it can send."""
        match mode_of(spec, address, self.data):
            case "properties":
                return self._properties(spec, address, pointer)
            case "items":
                return self._items(spec, address, pointer)
        value = slot_of(spec).resolve(address, self.data, self.resolver)
        if self.explain and spec.type == "array" and spec.items is not None:
            self._explain_list(spec, address, pointer)
        return value

    def _properties(
        self, spec: InputSpec, address: str, pointer: str
    ) -> dict[str, Any] | None:
        out: dict[str, Any] = {}
        any_bound = False
        lacking: list[str] = []
        unset: list[tuple[str, str]] = []
        for prop in properties_of(spec):
            where = child(address, prop.name)
            at = f"{pointer}/{pointer_part(prop.name)}"
            if not bound(prop, where, self.data):
                if prop.needed:
                    lacking.append(prop.name)
                    unset.append((at, where))
                continue
            any_bound = True
            value = self.value(prop, where, at)
            if value is not None:
                out[prop.name] = value
            elif prop.needed:
                lacking.append(prop.name)
                self.note(at, where, "It has no value right now.")
        # An object with nothing set yet says nothing: its required marks
        # already do. Once one property is set, the ones it lacks say so.
        if any_bound:
            for at, where in unset:
                self.note(at, where, "Set it: the template needs it.")
        if not any_bound or lacking:
            return None
        return complete(spec, out)

    def _items(self, spec: InputSpec, address: str, pointer: str) -> list[Any] | None:
        """The fixed items that have a value, in order; an item without
        one is left out of the list."""
        items = spec.items
        if items is None:  # not listable
            return None
        out: list[Any] = []
        item = singular(label_of(spec.name)) if spec.name else "Item"
        for index, where in enumerate(item_addresses(spec, address, self.data)):
            at = f"{pointer}/{index}"
            if not bound(items, where, self.data):
                # Nothing set yet: its required mark, or the save, says so.
                continue
            value = self.value(items, where, at)
            if value is None:
                self.note(
                    at, where, f"{item} {index + 1} is left out: it has no value."
                )
                continue
            out.append(value)
        if not out:
            return None
        if spec.min_items is not None and len(out) < spec.min_items:
            self.note(
                pointer,
                address,
                f"It needs at least {spec.min_items} items with a value.",
            )
            return None
        return out

    def _explain_list(self, spec: InputSpec, address: str, pointer: str) -> None:
        """The items of a list read whole that are left out, and why."""
        source = read_source(address, self.data)
        raw = (
            source.resolve(self.resolver)
            if source is not None
            else literal(spec, self.data.get(address))
        )
        items = parsed(raw)
        if not isinstance(items, list | tuple) or spec.items is None:
            return
        limit = spec.max_items
        if limit is not None and len(items) > limit:
            self.note(
                pointer,
                address,
                f"Only the first {limit} of {len(items)} items are sent.",
            )
        explained = 0
        for index, item in enumerate(items[:limit]):
            if item is None and spec.items.nullable:
                continue
            if coerce(spec.items, item) is not None:
                continue
            if explained < EXPLAINED:
                why = problem(spec.items, item) or "it has nothing the list can take"
                self.note(
                    f"{pointer}/{index}",
                    address,
                    f"Item {index + 1} is left out: {why}.",
                )
            explained += 1
        if explained > EXPLAINED:
            self.note(
                pointer, address, f"{explained - EXPLAINED} more items are left out."
            )


# What a binding uses -------------------------------------------------------


def slot_uses(spec: InputSpec, address: str, data: dict[str, Any]) -> Iterator[SlotUse]:
    """The slots the input uses as it is fed: its own, or its
    properties', or its items'."""
    match mode_of(spec, address, data):
        case "properties":
            for prop in properties_of(spec):
                yield from slot_uses(prop, child(address, prop.name), data)
        case "items":
            if spec.items is not None:
                for where in item_addresses(spec, address, data):
                    yield from slot_uses(spec.items, where, data)
        case _:
            yield SlotUse(slot_of(spec), data, address, address)


# What a save refuses -------------------------------------------------------


def save_problem(
    spec: InputSpec, address: str, data: dict[str, Any], path: str
) -> str | None:
    """Why the input's binding can't be stored, or ``None``. ``path``
    names it in the message (``trip.from``)."""
    stored = data.get(marker(address, MODE))
    mode = mode_of(spec, address, data)
    if stored is not None and mode is None:
        return f"{path} is set up a way this version no longer offers: set it up again"
    match mode:
        case "properties":
            for prop in properties_of(spec):
                where, named = child(address, prop.name), f"{path}.{prop.name}"
                if not bound(prop, where, data):
                    if prop.needed:
                        return f"{named} needs a value: the template needs it"
                    continue
                if (found := save_problem(prop, where, data, named)) is not None:
                    return found
            return None
        case "items":
            return _items_problem(spec, address, data, path)
    if (found := literal_problem(spec, data.get(address))) is not None:
        return f"The value of {path} doesn't fit the template: {found}"
    return None


def _holds_any(address: str, data: dict[str, Any]) -> bool:
    """Whether the binding sets anything at or under ``address``, but how
    it is fed."""
    mode = marker(address, MODE)
    return any(
        _has_fixed(value) and value not in ([], {})
        for key, value in data.items()
        if key != mode
        and not key.endswith("__watched")
        and (key == address or key.startswith((f"{address}.", f"{address}__")))
    )


def _items_problem(
    spec: InputSpec, address: str, data: dict[str, Any], path: str
) -> str | None:
    raw = data.get(marker(address, COUNT))
    if raw is not None and (
        isinstance(raw, bool) or not isinstance(raw, int) or raw < 0
    ):
        return f"{path} must count its items"
    items = spec.items
    if items is None:  # not listable
        return None
    for index, where in enumerate(item_addresses(spec, address, data)):
        named = f"{path}[{index + 1}]"
        if not bound(items, where, data) and not _holds_any(where, data):
            return f"{named} has nothing set: set it or remove it"
        if (found := save_problem(items, where, data, named)) is not None:
            return found
    return None
