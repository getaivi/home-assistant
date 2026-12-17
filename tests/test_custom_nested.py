"""A custom template's object and array inputs: an object fed property by
property, an array set up item by item or built from a list of entities,
one value as the escape hatch, and what the preview and a save say about
each."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.aivi import engine
from custom_components.aivi.custom import CustomRecord, custom_template
from custom_components.aivi.custom.coerce import coerce, literal_problem, problem
from custom_components.aivi.custom.nested import top_name
from custom_components.aivi.custom.pins import migrate
from custom_components.aivi.custom.schema import parse_inputs
from custom_components.aivi.editor import async_preview, stored_bindings
from custom_components.aivi.metadata import describe_template
from helpers import Resolver

INPUTS: dict[str, Any] = {
    "type": "object",
    "required": ["station", "trip", "departures"],
    "properties": {
        "station": {"type": "string", "maxLength": 40},
        "trip": {
            "type": "object",
            "required": ["from", "to", "via"],
            "properties": {
                "from": {"type": "string", "description": "Where it starts"},
                "to": {"type": "string"},
                "via": {"type": ["string", "null"]},
                "leg": {
                    "type": "object",
                    "required": ["line"],
                    "properties": {
                        "line": {"type": "string"},
                        "minutes": {"type": "integer", "minimum": 0},
                    },
                },
                # Fed with its object only: the name holds a separator.
                "odd.name": {"type": "string"},
            },
        },
        "departures": {
            "type": "array",
            "maxItems": 2,
            "items": {
                "type": "object",
                "required": ["line", "time", "destination"],
                "properties": {
                    "line": {"type": "string", "maxLength": 4},
                    "destination": {"type": ["string", "null"]},
                    "time": {"type": "string", "format": "date-time"},
                    "delay": {"type": ["number", "null"], "minimum": 0},
                    "kind": {"type": "string", "enum": ["bus", "tram"]},
                    "id": {"type": "string"},
                    "seen": {"type": "string", "format": "date-time"},
                    "tags": {
                        "type": "array",
                        "maxItems": 3,
                        "items": {"type": "string"},
                    },
                },
            },
        },
        "temps": {"type": "array", "maxItems": 3, "items": {"type": "number"}},
        "icon": {"type": "object", "format": "aivi-icon"},
        "status": {"type": "object", "format": "aivi-value"},
    },
}

RECORD = CustomRecord("tpl_1", "ver_1", "Trip", "1.0", INPUTS, {})
TEMPLATE = custom_template(RECORD)

#: Two departure sensors: a bus and a tram.
STATES = {
    "sensor.bus": "2026-12-15T10:04:00+00:00",
    "sensor.tram": "2026-12-15T10:09:00+00:00",
    "sensor.gone": "unavailable",
    "sensor.home": "Home",
    "sensor.work": "Work",
}
ATTRS: dict[str, dict[str, Any]] = {
    "sensor.bus": {"friendly_name": "Bus 42", "line": "42", "delay": 3},
    "sensor.tram": {"friendly_name": "Tram 7", "line": "7", "delay": -1},
    "sensor.gone": {"friendly_name": "Gone"},
}

#: Departures built from the two sensors: line and delay from attributes,
#: the time from the state, a fixed kind, the entity id.
DEPARTURES: dict[str, Any] = {
    "departures__mode": "entities",
    "departures__entities": ["sensor.bus", "sensor.tram"],
    "departures__read": {
        "line": {"source": "attribute", "attribute": "line"},
        "time": {"source": "state"},
        "delay": {"source": "attribute", "attribute": "delay"},
        "kind": {"source": "fixed", "value": "bus"},
        "id": {"source": "entity_id"},
        "tags": {"source": "fixed", "value": '["late"]'},
    },
}

TRIP: dict[str, Any] = {
    "trip__mode": "properties",
    "trip.from__entity": "sensor.home",
    "trip.to__template": "{{ 'Work' }}",
    "trip.leg__mode": "properties",
    "trip.leg.line": "S1",
    "trip.leg.minutes__entity": "sensor.minutes",
}


class ReportingResolver(Resolver):
    """A resolver that knows when each entity last reported."""

    def last_reported(self, entity_id: str) -> datetime | None:
        return datetime(2026, 12, 15, 9, 0, tzinfo=UTC) if entity_id else None


def resolver(**states: str) -> ReportingResolver:
    return ReportingResolver(
        {**STATES, "sensor.minutes": "12.4", **states},
        ATTRS,
        renders={"{{ 'Work' }}": "Work", "{{ [1, 'x', 2, 3, 4] }}": [1, "x", 2, 3, 4]},
    )


def bindings(**more: Any) -> dict[str, Any]:
    return {"station": "Central", **TRIP, **DEPARTURES, **more}


def spec(name: str) -> Any:
    return next(s for s in RECORD.specs if s.name == name)


def test_an_object_and_an_array_are_fed_by_parts() -> None:
    content = engine.resolve(TEMPLATE, bindings(), resolver())

    assert content == {
        "station": "Central",
        # A required property that may be null and reads nothing is null.
        "trip": {
            "from": "Home",
            "to": "Work",
            "via": None,
            "leg": {"line": "S1", "minutes": 12},
        },
        # The tram's delay is below its minimum: clamped, as every reading.
        "departures": [
            {
                "line": "42",
                "destination": None,
                "time": "2026-12-15T10:04:00+00:00",
                "delay": 3,
                "kind": "bus",
                "id": "sensor.bus",
                "tags": ["late"],
            },
            {
                "line": "7",
                "destination": None,
                "time": "2026-12-15T10:09:00+00:00",
                "delay": 0,
                "kind": "bus",
                "id": "sensor.tram",
                "tags": ["late"],
            },
        ],
    }


def test_an_object_waits_for_the_properties_it_needs() -> None:
    gone = bindings(**{"trip.from__entity": "sensor.gone"})
    del gone["trip.to__template"]

    # The object is required: nothing is sent.
    assert engine.resolve(TEMPLATE, gone, resolver()) is None
    assert TEMPLATE.explain is not None
    issues = TEMPLATE.explain(gone, resolver())
    assert {"pointer": "/trip/from", "address": "trip.from"} | {
        "message": "It has no value right now."
    } in issues
    assert {
        "pointer": "/trip/to",
        "address": "trip.to",
        "message": "Set it: the template needs it.",
    } in issues
    blocker = engine.blocker(TEMPLATE, gone, resolver())
    assert blocker is not None
    assert blocker.field == "trip"


def test_an_optional_object_with_nothing_bound_is_left_out() -> None:
    data = bindings(**{"trip.leg.line": "", "trip.leg.minutes__entity": ""})

    content = engine.resolve(TEMPLATE, data, resolver())

    assert content is not None
    assert "leg" not in content["trip"]


def test_entities_that_read_nothing_are_left_out_of_the_list() -> None:
    data = bindings(
        departures__entities=["sensor.gone", "sensor.bus", "sensor.tram", "sensor.x"]
    )

    content = engine.resolve(TEMPLATE, data, resolver())
    assert content is not None

    # Cut to maxItems first, then the item without a time is dropped.
    assert [item["id"] for item in content["departures"]] == ["sensor.bus"]
    assert TEMPLATE.explain is not None
    issues = TEMPLATE.explain(data, resolver())
    assert [i["message"] for i in issues if i["address"] == "departures"] == [
        "Only the first 2 of 4 entities are sent.",
        "sensor.gone is left out: line reads nothing it can use.",
    ]
    assert issues[-1]["pointer"] == "/departures/0"


def test_more_dropped_entities_are_counted() -> None:
    record = CustomRecord(
        "tpl_1",
        "ver_1",
        "Trip",
        None,
        {
            "type": "object",
            "properties": {
                "names": {
                    "type": "array",
                    "maxItems": 10,
                    "items": {"type": "number"},
                }
            },
        },
    )
    template = custom_template(record)
    data = {
        "names__mode": "entities",
        "names__entities": [f"sensor.n{i}" for i in range(5)],
    }
    assert template.explain is not None

    messages = [i["message"] for i in template.explain(data, Resolver())]

    assert messages[-1] == "2 more entities are left out."
    assert messages[0] == "sensor.n0 is left out: it reads nothing the list can take."
    assert engine.resolve(template, data, Resolver()) == {"names": []}


def test_items_of_one_value_read_each_entitys_state() -> None:
    data = bindings(
        temps__mode="entities",
        temps__entities=["sensor.a", "sensor.b"],
    )
    reads = resolver(**{"sensor.a": "20.5", "sensor.b": "21"})

    content = engine.resolve(TEMPLATE, data, reads)
    assert content is not None
    assert content["temps"] == [20.5, 21]

    data["temps__read"] = {"": {"source": "attribute", "attribute": "t"}}
    content = engine.resolve(TEMPLATE, data, reads)
    assert content is not None
    assert content["temps"] == []


def test_every_read_takes_what_it_names() -> None:
    data = bindings(
        departures__read={
            "line": {"source": "name"},
            "time": {"source": "last_reported"},
            "destination": {"source": "state"},
            "id": {"source": "nonsense"},
        },
        departures__entities=["sensor.home"],
    )

    content = engine.resolve(TEMPLATE, data, resolver())
    assert content is not None

    assert content["departures"] == [
        {
            "line": "sens",
            "time": "2026-12-15T09:00:00+00:00",
            "destination": "Home",
        }
    ]
    # Without a resolver that knows when an entity reported, no time.
    plain = Resolver(STATES, ATTRS, renders={"{{ 'Work' }}": "Work"})
    content = engine.resolve(TEMPLATE, data, plain)
    assert content is not None
    assert content["departures"] == []


def test_a_list_read_whole_says_what_it_leaves_out() -> None:
    data = bindings(**{"temps__template": "{{ [1, 'x', 2, 3, 4] }}"})
    assert TEMPLATE.explain is not None

    content = engine.resolve(TEMPLATE, data, resolver())
    issues = [i for i in TEMPLATE.explain(data, resolver()) if i["address"] == "temps"]

    assert content is not None
    assert content["temps"] == [1, 2, 3]
    assert [i["message"] for i in issues] == [
        "Only the first 3 of 5 items are sent.",
        "Item 2 is left out: it must be a number.",
    ]
    assert issues[1]["pointer"] == "/temps/1"


def test_a_fixed_list_explains_too() -> None:
    record = CustomRecord(
        "tpl_1",
        "ver_1",
        "T",
        None,
        {
            "type": "object",
            "properties": {
                "n": {"type": "array", "maxItems": 9, "items": {"type": "number"}}
            },
        },
    )
    template = custom_template(record)
    assert template.explain is not None

    issues = template.explain({"n": '["a", "b", "c", "d", null]'}, Resolver())

    # A null where the items may not be null is left out too.
    assert [i["message"] for i in issues][-1] == "2 more items are left out."
    assert template.explain({"n": "{}"}, Resolver()) == []


def test_the_parts_are_what_the_binding_reads() -> None:
    data = bindings()

    assert engine.dependencies(TEMPLATE, data) == {
        "sensor.bus",
        "sensor.tram",
        "sensor.home",
        "sensor.minutes",
    }
    assert engine.template_sources(TEMPLATE, data) == {"{{ 'Work' }}"}
    assert {use.address for use in engine.slot_uses(TEMPLATE, data)} == {
        "station",
        "trip.from",
        "trip.to",
        "trip.via",
        "trip.leg.line",
        "trip.leg.minutes",
        "temps",
        "icon",
        "status",
        "tap_url",
    }


@pytest.mark.parametrize(
    ("more", "message"),
    [
        ({}, None),
        (
            {"trip.from__entity": ""},
            "trip.from needs a value: the template needs it",
        ),
        (
            {"trip.leg.minutes": "soon", "trip.leg.minutes__entity": ""},
            "The value of trip.leg.minutes doesn't fit the template:"
            " it must be a number",
        ),
        (
            {"departures__read": {"time": {"source": "state"}}},
            "Each item of departures needs line: pick what it reads",
        ),
        (
            {
                "departures__read": {
                    **DEPARTURES["departures__read"],
                    "line": {"source": "attribute", "attribute": ""},
                }
            },
            "line of each item of departures: pick the attribute it reads",
        ),
        (
            {
                "departures__read": {
                    **DEPARTURES["departures__read"],
                    "kind": {"source": "fixed", "value": "ship"},
                }
            },
            "kind of each item of departures: it must be one of bus, tram",
        ),
        (
            {
                "departures__read": {
                    **DEPARTURES["departures__read"],
                    "kind": {"source": "fixed"},
                }
            },
            "kind of each item of departures: type its fixed value",
        ),
        (
            {
                "departures__read": {
                    **DEPARTURES["departures__read"],
                    "kind": {"source": "sky"},
                }
            },
            "kind of each item of departures: it reads nothing",
        ),
        ({"departures__entities": "sensor.bus"}, "departures must list entity ids"),
        (
            {"temps__mode": "entities", "temps__read": {"": "state"}},
            "Each item of temps: it reads nothing",
        ),
        (
            {"temps": "[1, 2, 3, 4]"},
            "The value of temps doesn't fit the template: it must have at most 3 items",
        ),
    ],
)
def test_a_save_says_what_a_part_lacks(
    more: dict[str, Any], message: str | None
) -> None:
    assert TEMPLATE.save_problem is not None
    assert TEMPLATE.save_problem(bindings(**more)) == message


def test_the_form_describes_the_parts() -> None:
    fields = {f["key"]: f for f in describe_template(TEMPLATE)["fields"]}

    trip = fields["trip"]
    assert trip["kind"] == "object"
    assert trip["modes"] == ["properties", "value"]
    assert trip["label"] == "Trip"
    props = {p["key"]: p for p in trip["properties"]}
    # A property with a separator in its name is fed with its object.
    assert list(props) == ["trip.from", "trip.to", "trip.via", "trip.leg"]
    assert props["trip.from"]["hint"] == "Where it starts"
    assert props["trip.from"]["required"] is True
    assert props["trip.via"]["required"] is False
    assert props["trip.from"]["slots"][""]["sources"] == [
        "entity",
        "attribute",
        "template",
    ]
    assert [p["key"] for p in props["trip.leg"]["properties"]] == [
        "trip.leg.line",
        "trip.leg.minutes",
    ]

    departures = fields["departures"]
    # A short list is set up item by item first; one item per entity and
    # one value stay on offer.
    assert departures["modes"] == ["items", "entities", "value"]
    element = departures["element"]
    assert element["key"] == "departures.*"
    assert element["label"] == "Departure"
    assert element["modes"] == ["properties", "value"]
    assert [p["key"] for p in element["properties"]][:2] == [
        "departures.*.line",
        "departures.*.destination",
    ]
    item = departures["item"]
    assert item["kind"] == "object"
    names = {p["name"]: p for p in item["properties"]}
    assert names["line"]["required"] is True
    assert names["destination"]["required"] is False
    assert names["kind"]["options"] == ["bus", "tram"]
    assert names["delay"]["kind"] == "number_literal"
    assert fields["temps"]["item"] == {
        "kind": "number_literal",
        "input": {"type": "number", "nullable": False},
    }

    # An Aivi icon or value is one value, never fed by its parts.
    assert fields["icon"]["kind"] == "icon"
    assert "modes" not in fields["icon"]
    assert fields["status"]["kind"] == "text"
    assert fields["status"]["slots"][""]["sources"] == [
        "entity",
        "attribute",
        "template",
    ]
    assert fields["station"]["label"] == "Station"


def test_a_version_move_carries_nested_bindings() -> None:
    renamed = CustomRecord(
        "tpl_1",
        "ver_2",
        "Trip",
        "2.0",
        {
            "type": "object",
            "properties": {
                "journey": {
                    "type": "object",
                    "x-renamed-from": "trip",
                    "properties": {"from": {"type": "string"}},
                },
            },
        },
    )

    moved, missing = migrate(renamed, {**TRIP, "station": "Central"})

    assert missing == []
    assert moved == {
        "journey__mode": "properties",
        "journey.from__entity": "sensor.home",
        "journey.to__template": "{{ 'Work' }}",
        "journey.leg__mode": "properties",
        "journey.leg.line": "S1",
        "journey.leg.minutes__entity": "sensor.minutes",
    }


@pytest.mark.parametrize(
    ("key", "name"),
    [
        ("trip", "trip"),
        ("trip__mode", "trip"),
        ("trip.from__entity", "trip"),
        ("a___entity", "a_"),
        ("tap_url", "tap_url"),
        ("departures__count", "departures"),
        ("departures.1.line__entity", "departures"),
    ],
)
def test_a_key_belongs_to_its_input(key: str, name: str) -> None:
    assert top_name(key) == name


def test_aivi_formats_and_limits() -> None:
    (icon, value, link, text, whole) = parse_inputs(
        {
            "inputs": {
                "properties": {
                    "icon": {"type": "object", "format": "aivi-icon"},
                    "value": {"type": "object", "format": "aivi-value"},
                    "link": {"type": "string", "format": "uri", "maxLength": 4000},
                    "text": {"type": "string"},
                    "whole": {"type": "integer"},
                }
            }
        }
    )

    assert icon.leaf
    assert not icon.splittable
    assert coerce(icon, " leaf.fill ") == "leaf.fill"
    assert coerce(icon, {"name": "drop", "rendering_mode": "x"}) == "drop"
    assert coerce(icon, "x" * 80) == "x" * 64
    assert coerce(value, 42) == "42"
    assert coerce(value, {"value": "Wet", "text_color": "blue", "formatter": "x"}) == {
        "value": "Wet",
        "text_color": "blue",
    }
    assert coerce(
        value, {"value": "2026-12-15T10:00:00+00:00", "formatter": "time_since"}
    ) == {
        "value": "2026-12-15T10:00:00+00:00",
        "formatter": "time_since",
    }
    assert coerce(value, {"value": "soon", "formatter": "time_until"}) is None
    assert coerce(value, {"text_color": "red"}) is None
    assert coerce(link, "https://example.com/" + "a" * 300) is None
    # Characters Aivi refuses are dropped from a reading.
    assert coerce(text, "Wet‮ soil\x00") == "Wet soil"
    assert coerce(whole, 2**60) is None

    assert literal_problem(icon, "leaf") is None
    assert literal_problem(icon, '{"name": "leaf"}') is None
    assert literal_problem(icon, '{"color": "red"}') == "it needs name"
    assert literal_problem(icon, "x" * 65) == "it must be at most 64 characters"
    assert problem(icon, 5) == "it must be text"
    assert problem(value, {"value": " "}) == "it can't be empty"
    assert problem(value, "a b") == "it has a character Aivi doesn't take"
    assert problem(text, "a‮b") == "it has a character Aivi doesn't take"
    assert problem(link, "https://example.com/" + "a" * 300) == (
        "it must be at most 256 characters"
    )
    assert problem(whole, True) == "it must be a number"
    assert problem(whole, 2**60) == "it must be a whole number"


def test_a_required_nullable_property_is_never_left_absent() -> None:
    trip = spec("trip")

    assert coerce(trip, {"from": "A", "to": "B"}) == {
        "from": "A",
        "to": "B",
        "via": None,
    }
    # Absent, it would be refused: a fixed value must say null.
    assert problem(trip, {"from": "A", "to": "B"}) == "it needs via"


async def test_the_preview_names_what_is_left_out(hass: HomeAssistant) -> None:
    for entity_id, state in STATES.items():
        hass.states.async_set(entity_id, state, ATTRS.get(entity_id, {}))
    data = bindings(departures__entities=["sensor.gone", "sensor.bus"])

    result = await async_preview(hass, TEMPLATE, data)

    assert result["content"]["departures"][0]["id"] == "sensor.bus"
    assert result["problems"] == [
        {
            "pointer": "/departures/0",
            "address": "departures",
            "message": "sensor.gone is left out: line reads nothing it can use.",
        }
    ]
    # Each property's source has its own feedback.
    assert result["fields"]["trip.from"]["status"] == "ok"
    assert "trip.to" not in result["fields"] or result["fields"]["trip.to"]

    quiet = await async_preview(hass, TEMPLATE, bindings())
    assert "problems" not in quiet


async def test_a_save_derives_what_nested_templates_watch(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.work", "Work")
    data = {
        "trip__mode": "properties",
        "trip.to__template": "{{ states('sensor.work') }}",
    }

    stored = stored_bindings(hass, TEMPLATE, data)

    assert stored["trip.to__watched"] == ["sensor.work"]


#: Departures set up item by item: the bus from its own sensors and a
#: typed line, the tram from a template and fixed values.
ITEMS: dict[str, Any] = {
    "departures__mode": "items",
    "departures__count": 2,
    "departures.0__mode": "properties",
    "departures.0.line": "42",
    "departures.0.time__entity": "sensor.bus",
    "departures.0.delay__entity": "sensor.bus",
    "departures.0.delay__attribute": "delay",
    "departures.1__mode": "properties",
    "departures.1.line__template": "{{ 'Work' }}",
    "departures.1.time": "2026-12-15T10:09:00+00:00",
    "departures.1.destination": "Depot",
}


def items(**more: Any) -> dict[str, Any]:
    data = {key: value for key, value in bindings().items() if "departures" not in key}
    return {**data, **ITEMS, **more}


def test_a_list_set_up_item_by_item() -> None:
    content = engine.resolve(TEMPLATE, items(), resolver())

    assert content is not None
    assert content["departures"] == [
        {
            "line": "42",
            "destination": None,
            "time": "2026-12-15T10:04:00+00:00",
            "delay": 3,
        },
        {
            "line": "Work",
            "destination": "Depot",
            "time": "2026-12-15T10:09:00+00:00",
        },
    ]
    # Each item's sources are watched like any field's.
    assert {"sensor.bus", "sensor.home"} <= engine.dependencies(TEMPLATE, items())
    assert engine.template_sources(TEMPLATE, items()) >= {"{{ 'Work' }}"}
    addresses = {use.address for use in engine.slot_uses(TEMPLATE, items())}
    assert {"departures.0.line", "departures.0.delay", "departures.1.line"} <= addresses


def test_an_item_without_a_value_is_left_out() -> None:
    # The bus reads nothing: its time is gone. The list keeps the tram.
    content = engine.resolve(
        TEMPLATE, items(**{"departures.0.time__entity": "sensor.gone"}), resolver()
    )
    assert content is not None
    assert [d["line"] for d in content["departures"]] == ["Work"]

    # An item past maxItems is not sent, and a list with no item set is
    # not bound: the template needs it.
    assert (
        len(
            engine.resolve(TEMPLATE, items(departures__count=5), resolver())[
                "departures"
            ]
        )
        == 2
    )  # type: ignore[index]
    assert (
        engine.resolve(
            TEMPLATE,
            {
                "station": "Central",
                **TRIP,
                "departures__mode": "items",
                "departures__count": 1,
            },
            resolver(),
        )
        is None
    )


def test_items_of_one_value_are_slots() -> None:
    data = items(
        temps__mode="items",
        temps__count=3,
        **{
            "temps.0": "1.5",
            "temps.1__entity": "sensor.minutes",
            "temps.2__entity": "sensor.gone",
        },
    )
    content = engine.resolve(TEMPLATE, data, resolver())
    assert content is not None
    assert content["temps"] == [1.5, 12.4]


@pytest.mark.parametrize(
    ("more", "message"),
    [
        ({}, None),
        (
            {
                "departures.1.line__template": "",
                "departures.1.time": "",
                "departures.1.destination": "",
            },
            "departures[2] has nothing set: set it or remove it",
        ),
        (
            {"departures.1.line__template": ""},
            "departures[2].line needs a value: the template needs it",
        ),
        (
            {"departures.0.line": "toolong"},
            "The value of departures[1].line doesn't fit the template:"
            " it must be at most 4 characters",
        ),
        ({"departures__count": "two"}, "departures must count its items"),
    ],
)
def test_a_save_says_what_an_item_lacks(
    more: dict[str, Any], message: str | None
) -> None:
    assert TEMPLATE.save_problem is not None
    assert TEMPLATE.save_problem(items(**more)) == message


async def test_the_preview_names_the_item_left_out(hass: HomeAssistant) -> None:
    for entity_id, state in STATES.items():
        hass.states.async_set(entity_id, state, ATTRS.get(entity_id, {}))
    data = items(**{"departures.0.time__entity": "sensor.gone"})

    result = await async_preview(hass, TEMPLATE, data)

    assert result["content"]["departures"][0]["line"] == "Work"
    assert {
        "pointer": "/departures/0",
        "address": "departures.0",
        "message": "Item 1 is left out: it has no value.",
    } in result["problems"]


def test_short_lists_start_item_by_item() -> None:
    from custom_components.aivi.custom.template import singular

    assert [
        singular(w) for w in ("Cars", "Batteries", "Boxes", "Parcels", "Glass", "Data")
    ] == [
        "Car",
        "Battery",
        "Box",
        "Parcel",
        "Item",
        "Item",
    ]
    record = CustomRecord(
        "tpl_2",
        "ver_1",
        "Lists",
        "1.0",
        {
            "type": "object",
            "properties": {
                "few": {"type": "array", "maxItems": 4, "items": {"type": "string"}},
                "many": {"type": "array", "maxItems": 8, "items": {"type": "string"}},
                "open": {"type": "array", "items": {"type": "string"}},
            },
        },
        {},
    )
    fields = {f["key"]: f for f in describe_template(custom_template(record))["fields"]}
    assert fields["few"]["modes"][0] == "items"
    assert fields["many"]["modes"][0] == "entities"
    assert fields["open"]["modes"][0] == "entities"
