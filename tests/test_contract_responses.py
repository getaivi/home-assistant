"""The wire contract's response side: every response shape Aivi's OpenAPI
document (``contract/aivi-openapi.json``) describes must parse."""

from __future__ import annotations

import json
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from openapi_core.testing import MockResponse

from custom_components.aivi.api import (
    ActivityInfo,
    AiohttpAiviClient,
    AiviAuthError,
    AiviNoSuchCallError,
    AiviNotCustomError,
    AiviNotFoundError,
    AiviRemovedError,
    AiviSubscriptionError,
    AiviTemplateMismatchError,
    AiviUnavailableError,
    AiviValidationError,
    PinnedTemplate,
    WidgetInfo,
)
from custom_components.aivi.custom.pins import KEEPS_RUNNING, Unreadable, async_pins
from helpers import OPENAPI, api_request

BASE = "https://api.example.test"


def assert_documented(
    method: str, path: str, status: int, body: Any, **kw: Any
) -> None:
    """``body`` is what Aivi documents for ``status`` on that operation."""
    OPENAPI.validate_response(
        api_request(method, path, **kw),
        MockResponse(
            json.dumps(body).encode(),
            status_code=status,
            content_type="application/json",
        ),
    )


def _client(hass: HomeAssistant) -> AiohttpAiviClient:
    return AiohttpAiviClient(async_get_clientsession(hass), BASE, "t")


PAGES = [
    {
        "items": [{"slug": "laundry", "name": "Laundry", "template": "progress"}],
        "next_cursor": "o:1",
    },
    {
        "items": [{"slug": "porch", "name": "Porch", "template": "switchboard"}],
        "next_cursor": None,
    },
]


@pytest.mark.parametrize(
    ("path", "method", "info"),
    [
        ("/widgets", "list_widgets", WidgetInfo),
        ("/activities", "list_activities", ActivityInfo),
    ],
)
async def test_documented_pages_parse(hass, aioclient_mock, path, method, info) -> None:
    for page in PAGES:
        assert_documented("get", path, 200, page)
    aioclient_mock.get(f"{BASE}{path}?cursor=o:1", json=PAGES[1])
    aioclient_mock.get(f"{BASE}{path}", json=PAGES[0])
    assert await getattr(_client(hass), method)() == [
        info("laundry", "Laundry", "progress"),
        info("porch", "Porch", "switchboard"),
    ]


INACTIVE = {
    "detail": "No active subscription was found",
    "code": "subscription_inactive",
    "expired_at": "2026-09-01T00:00:00Z",
}


UNAUTHORIZED = {"detail": "Could not validate credentials"}


SCHEMA_REFUSAL = {
    "detail": [
        {
            "type": "extra_forbidden",
            "loc": ["body", "content", "switchboard", "actions", 0, "state_text"],
            "msg": "Extra inputs are not permitted",
        }
    ]
}


@pytest.mark.parametrize("path", ["/widgets", "/activities"])
async def test_documented_listing_errors_parse(hass, aioclient_mock, path) -> None:
    assert_documented("get", path, 401, UNAUTHORIZED)
    assert_documented("get", path, 402, INACTIVE)
    assert_documented("get", path, 402, {**INACTIVE, "expired_at": None})
    for status, body, error in (
        (401, UNAUTHORIZED, AiviAuthError),
        (402, INACTIVE, AiviSubscriptionError),
    ):
        aioclient_mock.clear_requests()
        aioclient_mock.get(f"{BASE}{path}", status=status, json=body)
        with pytest.raises(error):
            await _client(hass).list_widgets() if path == "/widgets" else (
                await _client(hass).list_activities()
            )


async def test_documented_push_errors_parse(hass, aioclient_mock) -> None:
    content = {"template": "status", "state": {"value": "x"}}
    assert_documented("patch", "/widgets/demo", 422, SCHEMA_REFUSAL)
    aioclient_mock.patch(f"{BASE}/widgets/demo", status=422, json=SCHEMA_REFUSAL)
    with pytest.raises(AiviValidationError) as err:
        await _client(hass).push_widget("demo", content)
    assert err.value.unknown_field("state_text")

    too_large = {"detail": "Content exceeds the 4 KiB limit"}
    assert_documented("patch", "/widgets/demo", 422, too_large)
    aioclient_mock.clear_requests()
    aioclient_mock.patch(f"{BASE}/widgets/demo", status=422, json=too_large)
    with pytest.raises(AiviValidationError, match="4 KiB"):
        await _client(hass).push_widget("demo", content)

    not_found = {"detail": "Widget not found"}
    assert_documented("patch", "/widgets/demo", 404, not_found)
    aioclient_mock.clear_requests()
    aioclient_mock.patch(f"{BASE}/widgets/demo", status=404, json=not_found)
    with pytest.raises(AiviNotFoundError):
        await _client(hass).push_widget("demo", content)

    for status, body in ((400, {"detail": "Template mismatch"}), (402, INACTIVE)):
        assert_documented("patch", "/widgets/demo", status, body)
        assert_documented("patch", "/activities/demo", status, body)
        aioclient_mock.clear_requests()
        aioclient_mock.patch(f"{BASE}/activities/demo", status=status, json=body)
        with pytest.raises(
            AiviSubscriptionError if status == 402 else AiviTemplateMismatchError
        ):
            await _client(hass).push_activity("demo", "ONGOING", content)


PINNED = {
    "template_id": "0193f1c2-7d3e-7a11-9b2c-1d2e3f405162",
    "version_id": "0193f1c2-7d3e-7a11-9b2c-1d2e3f405163",
    "name": "Plant",
    "number": "2.1",
    "released": True,
    "hash": "ab" * 32,
    "document": {
        "inputs": {"type": "object", "properties": {"moisture": {"type": "integer"}}},
        "actions": {"water": {"kind": "button"}},
        "assets": {},
    },
}


@pytest.mark.parametrize(
    "body",
    [PINNED, {**PINNED, "number": None, "released": False, "name": None}],
    ids=["release", "draft"],
)
@pytest.mark.parametrize(
    ("kind", "collection"), [("widget", "widgets"), ("activity", "activities")]
)
async def test_the_documented_pinned_template_parses(
    hass, aioclient_mock, body, kind, collection
) -> None:
    path = f"/{collection}/plant/template"
    assert_documented("get", path, 200, body)
    aioclient_mock.get(f"{BASE}{path}", json=body)
    assert await _client(hass).get_pinned_template(kind, "plant") == PinnedTemplate(
        template_id=body["template_id"],
        version_id=body["version_id"],
        number=body["number"],
        released=body["released"],
        hash=body["hash"],
        document=body["document"],
        name=body["name"],
    )


@pytest.mark.parametrize(
    ("status", "body", "error", "code"),
    [
        (404, {"detail": "Widget not found"}, AiviNotFoundError, None),
        (
            404,
            {"detail": "Not a custom template", "code": "not_custom_template"},
            AiviNotCustomError,
            "not_custom_template",
        ),
        (
            404,
            {"detail": "Unavailable", "code": "version_unavailable"},
            AiviNotFoundError,
            "version_unavailable",
        ),
        (404, {"detail": "Not Found"}, AiviNoSuchCallError, None),
        (
            410,
            {"detail": "Taken down", "code": "template_removed"},
            AiviRemovedError,
            "template_removed",
        ),
        (
            503,
            {"detail": "Switched off", "code": "rendering_disabled"},
            AiviUnavailableError,
            "rendering_disabled",
        ),
        (401, UNAUTHORIZED, AiviAuthError, None),
        (402, INACTIVE, AiviSubscriptionError, "subscription_inactive"),
    ],
)
async def test_documented_pinned_template_errors_parse(
    hass, aioclient_mock, status, body, error, code
) -> None:
    for collection in ("widgets", "activities"):
        assert_documented("get", f"/{collection}/plant/template", status, body)
    aioclient_mock.get(f"{BASE}/widgets/plant/template", status=status, json=body)
    with pytest.raises(error) as err:
        await _client(hass).get_pinned_template("widget", "plant")
    assert type(err.value) is error
    assert getattr(err.value, "code", None) == code


@pytest.mark.parametrize(
    ("status", "body", "reason", "runs"),
    [
        (
            404,
            {"detail": "Not a custom template", "code": "not_custom_template"},
            Unreadable.NOT_CUSTOM,
            False,
        ),
        (
            404,
            {"detail": "Unavailable", "code": "version_unavailable"},
            Unreadable.UNAVAILABLE,
            True,
        ),
        (
            503,
            {"detail": "Switched off", "code": "rendering_disabled"},
            Unreadable.UNAVAILABLE,
            True,
        ),
        (
            410,
            {"detail": "Taken down", "code": "template_removed"},
            Unreadable.REMOVED,
            False,
        ),
        (404, {"detail": "Not Found"}, Unreadable.UNSUPPORTED, True),
        (404, {"detail": "Widget not found"}, Unreadable.GONE, True),
        (503, {"detail": "Down", "code": "other"}, Unreadable.CANNOT_CONNECT, True),
        (None, None, Unreadable.CANNOT_CONNECT, True),
    ],
)
async def test_each_refusal_of_a_pinned_template(
    hass, aioclient_mock, status, body, reason, runs
) -> None:
    """The table at ``pins.KEEPS_RUNNING``: what the panel says for each
    answer, and whether a stored binding keeps running."""
    url = f"{BASE}/widgets/plant/template"
    if status is None:
        aioclient_mock.get(url, exc=TimeoutError())
    else:
        assert_documented("get", "/widgets/plant/template", status, body)
        aioclient_mock.get(url, status=status, json=body)
    assert await async_pins(_client(hass), "widget", ["plant"]) == {"plant": reason}
    assert (reason in KEEPS_RUNNING) is runs


VALUES_INVALID = {
    "detail": "The values don't match the template's inputs.",
    "code": "values_invalid",
    "errors": [
        {
            "code": "maximum",
            "pointer": "/moisture",
            "offset": None,
            "message": "must be at most 100",
            "suggestion": None,
        }
    ],
    "warnings": [
        {
            "code": "undeclared",
            "pointer": "/extra",
            "offset": None,
            "message": "the template does not declare this input",
            "suggestion": None,
        }
    ],
}


CHECKER_UNAVAILABLE = {
    "detail": "The values could not be checked right now.",
    "code": "checker_unavailable",
}


@pytest.mark.parametrize("collection", ["widgets", "activities"])
async def test_documented_custom_push_answers_parse(
    hass, aioclient_mock, collection
) -> None:
    """A custom template's values: taken with warnings, refused as
    ``values_invalid``, or not checked for now (``checker_unavailable``)."""
    values = {"moisture": 400, "extra": 1}
    path = f"/{collection}/plant"
    client = _client(hass)

    async def push() -> None:
        if collection == "widgets":
            await client.push_widget("plant", values)
        else:
            await client.push_activity("plant", "ONGOING", values)

    taken = {"content": values, "warnings": VALUES_INVALID["warnings"]}
    if collection == "activities":
        taken["state"] = "ONGOING"
    assert_documented("patch", path, 200, taken)
    aioclient_mock.patch(f"{BASE}{path}", json=taken)
    await push()

    assert_documented("patch", path, 422, VALUES_INVALID)
    aioclient_mock.clear_requests()
    aioclient_mock.patch(f"{BASE}{path}", status=422, json=VALUES_INVALID)
    with pytest.raises(AiviValidationError) as refused:
        await push()
    assert refused.value.code == "values_invalid"
    assert "/moisture: must be at most 100" in str(refused.value)

    assert_documented("patch", path, 503, CHECKER_UNAVAILABLE)
    aioclient_mock.clear_requests()
    aioclient_mock.patch(f"{BASE}{path}", status=503, json=CHECKER_UNAVAILABLE)
    with pytest.raises(AiviUnavailableError) as unchecked:
        await push()
    assert unchecked.value.code == "checker_unavailable"


def test_the_documented_event_parses() -> None:
    """The stream's documented example frames carry events the command
    stream reads: their id, type, subject, expiry and press, and on a
    Live Activity's press the card it was made on."""
    response = OPENAPI.spec / "paths" / "/events" / "get" / "responses" / "200"
    stream = (response / "content" / "text/event-stream").read_value()
    widget, activity = (
        json.loads(line.removeprefix("data: "))
        for line in stream["example"].splitlines()
        if line.startswith("data: ")
    )
    assert widget["type"] == "widget.action.v1"
    assert widget["subject"] == {"kind": "widget", "slug": "living-room"}
    assert {"id", "expires_at", "request_id"} <= widget.keys()
    assert set(widget["data"]) == {"action", "kind", "value"}
    assert activity["type"] == "activity.action.v1"
    assert activity["subject"] == {"kind": "activity", "slug": "vacuum"}
    assert {"id", "expires_at", "request_id"} <= activity.keys()
    assert set(activity["data"]) == {"action", "kind", "instance_id"}
