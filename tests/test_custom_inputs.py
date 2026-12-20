"""A custom template's inputs: read from its document, values coerced to
what each input takes, fixed values checked before they are stored, and
the template the engine runs for a version."""

from __future__ import annotations

from typing import Any

import pytest

from custom_components.aivi.custom import (
    CustomRecord,
    custom_template,
    is_custom,
    record_of,
)
from custom_components.aivi.custom.coerce import coerce, literal_problem
from custom_components.aivi.custom.pins import migrate, missing_inputs
from custom_components.aivi.custom.schema import (
    InputSpec,
    parse_actions,
    parse_inputs,
)
from custom_components.aivi.engine import resolve
from custom_components.aivi.metadata import describe_template
from helpers import Resolver

INPUTS: dict[str, Any] = {
    "type": "object",
    "required": ["moisture", "room", "eta"],
    "properties": {
        "moisture": {
            "type": "integer",
            "minimum": 0,
            "maximum": 100,
            "x-unit": "%",
            "description": "Soil moisture",
        },
        "room": {"type": "string", "maxLength": 5},
        "eta": {"type": ["string", "null"], "format": "date-time"},
        "mode": {"type": "string", "enum": ["eco", "boost"], "default": "eco"},
        "on": {"type": "boolean"},
        "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 2},
        "spot": {
            "type": "object",
            "required": ["x"],
            "properties": {"x": {"type": "number"}, "y": {"type": "number"}},
        },
        # Reserved and nested names are the push's own, never inputs.
        "template": {"type": "string"},
        "a__b": {"type": "string"},
    },
}

RECORD = CustomRecord(
    template_id="tpl_1",
    version_id="ver_1",
    name="Plant",
    number="1.0",
    inputs=INPUTS,
    actions={"water": {"kind": "button"}, "lamp": {"kind": "toggle"}},
)


def spec(name: str) -> InputSpec:
    return next(s for s in RECORD.specs if s.name == name)


def test_inputs_are_read_from_the_document() -> None:
    specs = {s.name: s for s in parse_inputs({"inputs": INPUTS})}

    assert list(specs) == ["moisture", "room", "eta", "mode", "on", "tags", "spot"]
    assert specs["moisture"].needed
    assert specs["moisture"].unit == "%"
    # Nullable or defaulted inputs need no value of their own.
    assert not specs["eta"].needed
    assert specs["eta"].nullable
    assert not specs["mode"].needed
    assert specs["tags"].items == InputSpec("string")
    assert [p.name for p in specs["spot"].properties] == ["x", "y"]
    assert [(a.name, a.kind) for a in parse_actions({"actions": RECORD.actions})] == [
        ("water", "button"),
        ("lamp", "toggle"),
    ]


def test_a_document_outside_the_subset_is_read_as_far_as_it_goes() -> None:
    assert parse_inputs({}) == ()
    assert parse_inputs({"inputs": {"type": "array"}}) == ()
    specs = parse_inputs(
        {
            "inputs": {
                "properties": {
                    "odd": {"type": ["string", "number"]},
                    "ok": {"type": "number", "x-later-keyword": 1},
                }
            }
        }
    )
    assert [s.name for s in specs] == ["ok"]
    assert parse_actions({"actions": {"x": {"kind": "slider"}, "y": 3}}) == ()


@pytest.mark.parametrize(
    ("name", "value", "expected"),
    [
        ("moisture", "42.6", 43),
        ("moisture", "140", 100),
        ("moisture", "-3", 0),
        ("moisture", "wet", None),
        ("moisture", "unavailable", None),
        ("room", " Living room ", "Livin"),
        ("eta", "2026-12-14T10:00:00+00:00", "2026-12-14T10:00:00+00:00"),
        ("eta", "soon", None),
        ("mode", "boost", "boost"),
        ("mode", "turbo", None),
        ("on", "on", True),
        ("on", "off", False),
        ("tags", '["a", "b", "c"]', ["a", "b"]),
        ("tags", "['a', 7]", ["a", "7"]),
        ("tags", "not a list", None),
        ("spot", '{"x": 1, "y": "2"}', {"x": 1, "y": 2}),
        ("spot", {"y": 2}, None),
    ],
)
def test_readings_are_coerced_to_what_the_input_takes(
    name: str, value: Any, expected: Any
) -> None:
    assert coerce(spec(name), value) == expected


@pytest.mark.parametrize(
    ("name", "value", "problem"),
    [
        ("moisture", 40, None),
        ("moisture", "", None),
        ("moisture", 140, "it must be at most 100"),
        ("moisture", 4.5, "it must be a whole number"),
        ("room", "Kitchen", "it must be at most 5 characters"),
        ("eta", "tomorrow", "it must be a date and time"),
        ("mode", "turbo", "it must be one of eco, boost"),
        ("on", "maybe", "it must be true or false"),
        ("tags", "[1", "it isn't valid JSON"),
        ("tags", '["a", "b", "c"]', "it must have at most 2 items"),
        ("spot", '{"y": 1}', "it needs x"),
        ("spot", '{"x": 1, "z": 1}', "it has no property z"),
        ("spot", '{"x": "far"}', "x: it must be a number"),
    ],
)
def test_fixed_values_must_fit_as_they_are(
    name: str, value: Any, problem: str | None
) -> None:
    assert literal_problem(spec(name), value) == problem


def test_the_content_is_the_values_by_input_name() -> None:
    template = custom_template(RECORD)
    bindings = {
        "moisture__entity": "sensor.soil",
        "room": "Living room",
        "tags__template": "{{ ['a', 'b'] }}",
        "mode": "boost",
        "tap_url": "https://example.com/plant",
    }
    resolver = Resolver(
        {"sensor.soil": "61.4"}, renders={"{{ ['a', 'b'] }}": ["a", "b"]}
    )

    content = resolve(template, bindings, resolver)

    # No template key: Aivi takes a custom resource's values as they are.
    # A required input that may be null is sent as null while it reads
    # nothing; an optional one is left out.
    assert content == {
        "moisture": 61,
        "room": "Livin",
        "eta": None,
        "mode": "boost",
        "tags": ["a", "b"],
        "tap_url": "https://example.com/plant",
    }


def test_content_waits_for_a_needed_input() -> None:
    template = custom_template(RECORD)

    assert resolve(template, {"room": "Den"}, Resolver()) is None


def test_a_save_refuses_a_fixed_value_that_does_not_fit() -> None:
    template = custom_template(RECORD)
    assert template.save_problem is not None

    assert template.save_problem({"moisture": 40, "room": "Den"}) is None
    assert (
        template.save_problem({"moisture": 400, "room": "Den"})
        == "The value of moisture doesn't fit the template: it must be at most 100"
    )


def test_the_form_follows_the_input_types() -> None:
    fields = {f["key"]: f for f in describe_template(custom_template(RECORD))["fields"]}

    assert fields["moisture"]["kind"] == "number_literal"
    assert fields["moisture"]["required"]
    assert fields["moisture"]["hint"] == "Soil moisture"
    assert fields["moisture"]["input"]["unit"] == "%"
    assert fields["mode"]["options"] == ["eco", "boost"]
    assert fields["on"]["options"] == ["true", "false"]
    assert fields["room"]["kind"] == "text"
    assert fields["tap_url"]["advanced"]
    # An array is read whole: from an attribute or a template.
    assert set(fields["tags"]["slots"][""]["sources"]) == {"attribute", "template"}


def test_presses_are_taken_only_from_a_version_with_actions() -> None:
    assert {e.type for e in custom_template(RECORD).inputs} == {
        "toggle_on",
        "toggle_off",
        "pressed",
    }
    quiet = CustomRecord("tpl_1", "ver_1", "Plant", None, INPUTS, {})
    assert custom_template(quiet).inputs == ()
    assert custom_template(quiet).routes is None


def test_a_record_survives_storage() -> None:
    stored = RECORD.as_stored()

    assert record_of({"custom": stored}) == RECORD
    assert is_custom({"template": "custom"})
    assert not is_custom({"template": "progress"})
    for broken in (None, [], {**stored, "version_id": ""}, {**stored, "number": 1}):
        assert CustomRecord.parse(broken) is None


def test_a_version_move_keeps_renamed_inputs() -> None:
    moved = CustomRecord(
        "tpl_1",
        "ver_2",
        "Plant",
        "2.0",
        {
            "type": "object",
            "required": ["level", "room"],
            "properties": {
                "level": {"type": "integer", "x-renamed-from": ["moisture"]},
                "room": {"type": "string"},
            },
        },
    )
    bindings = {
        "moisture__entity": "sensor.soil",
        "moisture__template": "{{ 1 }}",
        "room": "Den",
        "tags": "[]",
        "tap_url": "https://example.com",
    }

    assert migrate(moved, bindings) == (
        {
            "level__entity": "sensor.soil",
            "level__template": "{{ 1 }}",
            "room": "Den",
            "tap_url": "https://example.com",
        },
        [],
    )
    assert migrate(moved, {"room": "Den"})[1] == ["level"]
    assert missing_inputs(moved.specs, {"level": " ", "room": "Den"}) == ["level"]


@pytest.mark.parametrize(
    ("schema", "value", "expected"),
    [
        ({"type": "string", "format": "date"}, "2026-12-14", "2026-12-14"),
        ({"type": "string", "format": "date"}, "2026-12-14T23:30:00", "2026-12-14"),
        ({"type": "string", "format": "date"}, "someday", None),
        (
            {"type": "string", "format": "uri"},
            "https://example.com/a",
            "https://example.com/a",
        ),
        ({"type": "string", "format": "uri"}, "not a url", None),
        ({"type": "string", "minLength": 3}, "ab", None),
        ({"type": "string"}, ["a"], None),
        ({"type": "number", "enum": [1, 2]}, "2", 2),
        ({"type": "number", "enum": [1, 2]}, "3", None),
        (
            {"type": "array", "items": {"type": ["number", "null"]}},
            '[1, null, "x"]',
            [1, None],
        ),
        ({"type": "array", "items": {"type": "number"}}, "(1, 2)", [1, 2]),
        ({"type": "array", "items": {"type": "number"}}, "x" * 70_000, None),
        (
            {"type": "object", "properties": {"a": {"type": ["string", "null"]}}},
            {"a": None, "b": 1},
            {"a": None},
        ),
        ({"type": "object", "properties": {}}, "[]", None),
    ],
)
def test_more_readings(schema: dict[str, Any], value: Any, expected: Any) -> None:
    (parsed,) = parse_inputs({"inputs": {"properties": {"x": schema}}})
    assert coerce(parsed, value) == expected


def test_a_date_from_a_moment_is_its_local_day() -> None:
    from datetime import UTC, date, datetime

    (parsed,) = parse_inputs(
        {"inputs": {"properties": {"x": {"type": "string", "format": "date"}}}}
    )
    assert coerce(parsed, date(2026, 12, 14)) == "2026-12-14"
    assert coerce(parsed, datetime(2026, 12, 14, 12, tzinfo=UTC)) == "2026-12-14"
    assert coerce(parsed, "2026-12-14T12:00:00+00:00") == "2026-12-14"


@pytest.mark.parametrize(
    ("schema", "value", "problem"),
    [
        ({"type": "string"}, 5, "it must be text"),
        ({"type": "string", "minLength": 3}, "ab", "it must be at least 3 characters"),
        ({"type": "string", "format": "date"}, "x", "it must be a date (YYYY-MM-DD)"),
        ({"type": "string", "format": "uri"}, "x", "it must be a URL"),
        ({"type": "number"}, "x", "it must be a number"),
        ({"type": "number", "minimum": 1}, 0, "it must be at least 1"),
        ({"type": "number", "enum": [1, 2]}, 3, "it must be one of 1, 2"),
        (
            {"type": "array", "items": {"type": "number"}},
            '["a"]',
            "item 1: it must be a number",
        ),
        (
            {"type": "array", "items": {"type": "number"}},
            '{"a": 1}',
            "it must be a JSON list",
        ),
        ({"type": "object", "properties": {}}, "[1]", "it must be a JSON object"),
        (
            {"type": "object", "properties": {"a": {"type": "number"}}},
            '{"a": null}',
            "a: it can't be empty",
        ),
        ({"type": "object", "properties": {"a": {"type": "number"}}}, "{}", None),
    ],
)
def test_more_fixed_values(
    schema: dict[str, Any], value: Any, problem: str | None
) -> None:
    (parsed,) = parse_inputs({"inputs": {"properties": {"x": schema}}})
    assert literal_problem(parsed, value) == problem
