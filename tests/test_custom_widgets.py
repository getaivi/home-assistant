"""Widgets and Live Activities of custom templates: fed from the version
stored with the binding, followed when the widget moves to another
version, and their presses delivered as events and answered."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

from custom_components.aivi.api import (
    AiviNotFoundError,
    AiviRemovedError,
    AiviUnavailableError,
    AiviValidationError,
    PinnedTemplate,
    WidgetInfo,
)
from custom_components.aivi.const import (
    CONF_BINDINGS,
    CONF_NAME,
    CONF_SLUG,
    CONF_TEMPLATE,
    DOMAIN,
    EVENT_ACTION,
    SUBENTRY_WIDGET,
)
from custom_components.aivi.custom import CustomRecord, record_of
from custom_components.aivi.logbook import describe_press
from custom_components.aivi.push import ANSWER_DELAY_SECONDS, BUTTON_WAIT_SECONDS
from custom_components.aivi.runtime.account import PIN_CHECK_INTERVAL
from custom_components.aivi.runtime.issues import issue_id
from helpers import (
    FakeAiviClient,
    account_entry,
    advance,
    entity_id_of,
    tile_press,
    until,
)

pytestmark = pytest.mark.usefixtures("inject_fake_client")

DOC_1: dict[str, Any] = {
    "inputs": {
        "type": "object",
        "required": ["moisture"],
        "properties": {"moisture": {"type": "integer", "maximum": 100}},
    },
    "actions": {"water": {"kind": "button"}},
}

#: Version 2 renames the input: a binding follows it on its own.
DOC_2: dict[str, Any] = {
    "inputs": {
        "type": "object",
        "required": ["level"],
        "properties": {
            "level": {"type": "integer", "x-renamed-from": ["moisture"]},
        },
    },
    "actions": {"water": {"kind": "button"}},
}

#: Version 3 needs an input nothing feeds yet.
DOC_3: dict[str, Any] = {
    "inputs": {
        "type": "object",
        "required": ["moisture", "room"],
        "properties": {
            "moisture": {"type": "integer"},
            "room": {"type": "string"},
        },
    },
}


@pytest.fixture
def widgets() -> list[WidgetInfo]:
    return [
        WidgetInfo("plant", "Plant", "custom"),
        WidgetInfo("laundry", "Laundry", "progress"),
    ]


def record(version_id: str = "ver_1", doc: dict[str, Any] = DOC_1) -> CustomRecord:
    return CustomRecord.from_document(
        doc, template_id="tpl_1", version_id=version_id, name="Plant", number="1.0"
    )


#: The versions of the plant template: number and document.
VERSIONS: dict[str, tuple[str | None, dict[str, Any]]] = {
    "ver_1": ("1.0", DOC_1),
    "ver_2": ("2.0", DOC_2),
    "ver_3": ("3.0", DOC_3),
}


def pin(
    fake: FakeAiviClient,
    version_id: str,
    *,
    digest: str | None = None,
    doc: dict[str, Any] | None = None,
    name: str | None = "Plant",
) -> None:
    """The plant widget draws ``version_id`` of the plant template."""
    number, document = VERSIONS.get(version_id, (None, DOC_1))
    fake.pinned[("widget", "plant")] = PinnedTemplate(
        template_id="tpl_1",
        version_id=version_id,
        number=number,
        released=number is not None,
        hash=digest,
        document=doc or document,
        name=name,
    )


def plant_subentry(bindings: dict[str, Any] | None = None) -> ConfigSubentryData:
    return ConfigSubentryData(
        data={
            CONF_SLUG: "plant",
            CONF_NAME: "Plant",
            CONF_TEMPLATE: "custom",
            CONF_BINDINGS: {"moisture__entity": "sensor.soil"}
            if bindings is None
            else bindings,
            "custom": record().as_stored(),
        },
        subentry_type=SUBENTRY_WIDGET,
        title="Plant",
        unique_id=None,
    )


@pytest.fixture(autouse=True)
def versions(fake_client: FakeAiviClient) -> None:
    pin(fake_client, "ver_1")


async def setup_plant(hass: HomeAssistant, *subentries: ConfigSubentryData) -> Any:
    hass.states.async_set("sensor.soil", "61.6")
    entry = account_entry(hass, *(subentries or (plant_subentry(),)))
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def plant_subentry_id(entry: Any) -> str:
    return next(
        sid for sid, sub in entry.subentries.items() if sub.data["slug"] == "plant"
    )


async def test_a_custom_widget_is_fed_its_values(
    hass: HomeAssistant, fake_client: FakeAiviClient
) -> None:
    await setup_plant(hass)

    # The values by input name, coerced, and no template key.
    assert fake_client.last_push == ("plant", {"moisture": 62})


@pytest.mark.parametrize("stale_after", [None, 3600])
async def test_staleness_is_the_widgets_setting_never_content(
    hass: HomeAssistant, fake_client: FakeAiviClient, stale_after: int | None
) -> None:
    """Unset unless picked; picked, it goes as the widget's `stale_after`
    and the template reads `$stale` itself."""
    subentry = plant_subentry()
    if stale_after is not None:
        subentry["data"] = {**subentry["data"], "stale_after": stale_after}

    await setup_plant(hass, subentry)

    assert fake_client.last_push == ("plant", {"moisture": 62})
    assert fake_client.stale_afters[-1] == stale_after


async def test_it_runs_without_aivi_answering_for_templates(
    hass: HomeAssistant, fake_client: FakeAiviClient
) -> None:
    """The stored version is all a binding needs: an Aivi API without
    templates (or one that is down for them) changes nothing."""
    fake_client.no_templates = True

    entry = await setup_plant(hass)

    assert fake_client.last_push == ("plant", {"moisture": 62})
    assert record_of(entry.subentries[plant_subentry_id(entry)].data) == record()


async def test_a_moved_version_is_followed_with_renamed_inputs(
    hass: HomeAssistant, fake_client: FakeAiviClient
) -> None:
    pin(fake_client, "ver_2")

    entry = await setup_plant(hass)
    await until(hass, lambda: fake_client.last_push == ("plant", {"level": 62}), "v2")

    data = entry.subentries[plant_subentry_id(entry)].data
    assert data[CONF_BINDINGS] == {"level__entity": "sensor.soil"}
    stored = record_of(data)
    assert stored is not None
    assert (stored.version_id, stored.number) == ("ver_2", "2.0")


async def test_a_version_that_needs_new_inputs_pauses_the_widget(
    hass: HomeAssistant, fake_client: FakeAiviClient, hass_ws_client
) -> None:
    pin(fake_client, "ver_3")

    entry = await setup_plant(hass)
    subentry_id = plant_subentry_id(entry)
    issues = ir.async_get(hass)
    await until(
        hass,
        lambda: (
            issues.async_get_issue(
                DOMAIN, issue_id("custom_inputs_needed", subentry_id)
            )
            is not None
        ),
        "the repair issue",
    )
    pushes = len(fake_client.pushes)
    hass.states.async_set("sensor.soil", "20")
    await advance(hass, 30)
    assert len(fake_client.pushes) == pushes

    ws = await hass_ws_client(hass)
    await ws.send_json_auto_id({"type": "aivi/config"})
    widget = (await ws.receive_json())["result"]["accounts"][0]["widgets"][0]
    assert widget["stale"] is True
    assert widget["custom"]["version_id"] == "ver_1"

    # Saved again for the new version, with its new input: running again.
    await ws.send_json_auto_id(
        {
            "type": "aivi/save",
            "entry_id": entry.entry_id,
            "subentry_id": subentry_id,
            "slug": "plant",
            "name": "Plant",
            "template": "custom",
            "bindings": {"moisture__entity": "sensor.soil", "room": "Den"},
            "custom": record("ver_3", DOC_3).as_stored(),
        }
    )
    assert (await ws.receive_json())["success"]
    await hass.async_block_till_done()
    assert fake_client.last_push == ("plant", {"moisture": 20, "room": "Den"})
    assert (
        issues.async_get_issue(DOMAIN, issue_id("custom_inputs_needed", subentry_id))
        is None
    )


async def test_a_widget_that_no_longer_draws_the_template_pauses(
    hass: HomeAssistant, fake_client: FakeAiviClient
) -> None:
    fake_client.pinned.clear()

    entry = await setup_plant(hass)

    await until(
        hass,
        lambda: plant_subentry_id(entry) in entry.runtime_data.stale,
        "paused",
    )


async def test_an_aivi_without_the_call_changes_nothing(
    hass: HomeAssistant, fake_client: FakeAiviClient
) -> None:
    """An older Aivi API (or one rolled back) answers 404 for the pinned
    version: bindings keep running on the version they store."""
    fake_client.no_templates = True

    entry = await setup_plant(hass)
    await hass.async_block_till_done()

    assert plant_subentry_id(entry) not in entry.runtime_data.stale
    assert fake_client.last_push == ("plant", {"moisture": 62})


@pytest.mark.parametrize(
    ("error", "paused"),
    [
        (AiviNotFoundError(code="version_unavailable"), False),
        (AiviUnavailableError(code="rendering_disabled"), False),
        (AiviNotFoundError("Widget not found"), False),
        (AiviRemovedError(code="template_removed"), True),
    ],
)
async def test_what_a_version_aivi_holds_back_does(
    hass: HomeAssistant, fake_client: FakeAiviClient, error: Exception, paused: bool
) -> None:
    """Held back for a while, switched off, or the widget gone: the binding
    runs as it is. Taken down: it stops."""
    fake_client.pin_errors["widget", "plant"] = error

    entry = await setup_plant(hass)
    await hass.async_block_till_done()

    if paused:
        await until(
            hass, lambda: plant_subentry_id(entry) in entry.runtime_data.stale, "paused"
        )
    else:
        assert plant_subentry_id(entry) not in entry.runtime_data.stale
        assert fake_client.last_push == ("plant", {"moisture": 62})


async def test_another_503_is_aivi_unreachable(
    hass: HomeAssistant, fake_client: FakeAiviClient, hass_ws_client
) -> None:
    fake_client.pin_errors["widget", "plant"] = AiviUnavailableError(code="other")
    entry = await setup_plant(hass)
    ws = await hass_ws_client(hass)

    listing = {"type": "aivi/widgets", "entry_id": entry.entry_id}
    widgets = {w["slug"]: w for w in (await ws_call(ws, listing))["result"]["widgets"]}

    assert widgets["plant"]["custom"] == {"reason": "cannot_connect"}


async def test_a_changed_draft_is_followed_by_its_hash(
    hass: HomeAssistant, fake_client: FakeAiviClient
) -> None:
    """A draft can change under the same version id: the document's hash
    says it did."""
    pin(fake_client, "ver_1", digest="aaa")
    subentry = plant_subentry()
    subentry["data"] = {
        **subentry["data"],
        "custom": replace(record(), hash="aaa").as_stored(),
    }
    entry = await setup_plant(hass, subentry)
    await hass.async_block_till_done()
    assert fake_client.last_push == ("plant", {"moisture": 62})

    # The draft renamed its input, under the same id.
    pin(fake_client, "ver_1", digest="bbb", doc=DOC_2, name=None)
    await entry.runtime_data.async_check_pins()
    await until(hass, lambda: fake_client.last_push == ("plant", {"level": 62}), "v1'")
    stored = record_of(entry.subentries[plant_subentry_id(entry)].data)
    assert stored is not None
    assert (stored.hash, stored.name) == ("bbb", "Plant")


async def test_refused_values_check_the_version_again(
    hass: HomeAssistant, fake_client: FakeAiviClient, freezer
) -> None:
    """Aivi refusing the values most often means the widget moved: the
    versions are read again, at most once a minute."""
    refused = AiviValidationError("Values don't fit", code="values_invalid")
    await setup_plant(hass)

    async def refuse(value: str) -> None:
        fake_client.push_error = None
        hass.states.async_set("sensor.soil", "1")
        await advance(hass, 10)
        fake_client.push_error = refused
        hass.states.async_set("sensor.soil", value)
        await advance(hass, 10)

    reads = fake_client.template_reads
    await refuse("40")
    assert fake_client.template_reads == reads + 1
    await refuse("41")
    assert fake_client.template_reads == reads + 1

    freezer.tick(PIN_CHECK_INTERVAL)
    pin(fake_client, "ver_2")
    await refuse("42")
    # One call answers the version and its inputs.
    assert fake_client.template_reads == reads + 2
    fake_client.push_error = None
    hass.states.async_set("sensor.soil", "43")
    await advance(hass, 10)
    assert fake_client.last_push == ("plant", {"level": 43})


async def test_a_press_is_delivered_as_an_event_and_answered(
    hass: HomeAssistant,
    fake_client: FakeAiviClient,
    entity_registry: er.EntityRegistry,
) -> None:
    bus: list[Event] = []
    hass.bus.async_listen(EVENT_ACTION, callback(lambda event: bus.append(event)))
    entry = await setup_plant(hass)
    subentry_id = plant_subentry_id(entry)
    presses = entity_id_of(entity_registry, "event", f"{subentry_id}_presses")
    assert presses is not None
    stream = entry.runtime_data.commands
    assert stream is not None
    await until(hass, lambda: stream.health.connected, "stream open")
    pushes = len(fake_client.pushes)

    fake_client.emit(tile_press("water", slug="plant", kind="button", data={"row": 2}))
    await until(hass, lambda: len(bus) == 1, "the bus event")
    assert bus[0].data["action"] == "water"
    assert bus[0].data["data"] == {"row": 2}

    # The event entity fires for it, though no entity here was pressed.
    await until(
        hass,
        lambda: (
            (state := hass.states.get(presses)) is not None
            and state.attributes.get("event_type") == "pressed"
        ),
        "the event entity",
    )
    record = entry.runtime_data.inputs.log.records()[-1]
    assert record.outcome.value == "delivered"
    assert record.details["label"] == "water"

    # The phone waits for an answer: the same values go again, before it
    # gives up on a button.
    assert ANSWER_DELAY_SECONDS < BUTTON_WAIT_SECONDS
    await advance(hass, BUTTON_WAIT_SECONDS - 1)
    assert len(fake_client.pushes) == pushes + 1
    assert fake_client.last_push == ("plant", {"moisture": 62})


async def test_a_version_without_actions_takes_no_presses(
    hass: HomeAssistant, fake_client: FakeAiviClient, entity_registry: er.EntityRegistry
) -> None:
    pin(fake_client, "ver_3")
    subentry = plant_subentry()
    subentry["data"] = {
        **subentry["data"],
        "custom": record("ver_3", DOC_3).as_stored(),
    }

    entry = await setup_plant(hass, subentry)

    assert (
        entity_id_of(entity_registry, "event", f"{plant_subentry_id(entry)}_presses")
        is None
    )


async def ws_call(ws: Any, msg: dict[str, Any]) -> dict[str, Any]:
    await ws.send_json_auto_id(msg)
    return await ws.receive_json()


async def test_the_panel_lists_custom_widgets_with_their_version(
    hass: HomeAssistant, fake_client: FakeAiviClient, hass_ws_client
) -> None:
    entry = await setup_plant(hass)
    ws = await hass_ws_client(hass)
    listing = {"type": "aivi/widgets", "entry_id": entry.entry_id}

    widgets = {w["slug"]: w for w in (await ws_call(ws, listing))["result"]["widgets"]}
    assert widgets["plant"]["supported"] is True
    assert widgets["plant"]["custom"] == {
        "template_id": "tpl_1",
        "version_id": "ver_1",
        "name": "Plant",
        "number": "1.0",
    }
    assert "custom" not in widgets["laundry"]

    # Any version is read, someone else's older release too.
    pin(fake_client, "ver_0", name=None)
    widgets = {w["slug"]: w for w in (await ws_call(ws, listing))["result"]["widgets"]}
    assert widgets["plant"]["supported"] is True
    assert widgets["plant"]["custom"]["name"] == ""

    fake_client.pinned.clear()
    widgets = {w["slug"]: w for w in (await ws_call(ws, listing))["result"]["widgets"]}
    assert widgets["plant"]["supported"] is False
    assert widgets["plant"]["custom"] == {"reason": "not_custom"}

    fake_client.no_templates = True
    widgets = {w["slug"]: w for w in (await ws_call(ws, listing))["result"]["widgets"]}
    assert widgets["plant"]["custom"] == {"reason": "unsupported"}
    assert widgets["laundry"]["supported"] is True

    fake_client.no_templates = False
    pin(fake_client, "ver_1")
    fake_client.reachable = False
    msg = await ws_call(ws, listing)
    assert not msg["success"]


async def test_listing_a_moved_version_follows_it(
    hass: HomeAssistant, fake_client: FakeAiviClient, hass_ws_client
) -> None:
    entry = await setup_plant(hass)
    pin(fake_client, "ver_2")
    ws = await hass_ws_client(hass)

    await ws_call(ws, {"type": "aivi/widgets", "entry_id": entry.entry_id})
    await hass.async_block_till_done()

    assert fake_client.last_push == ("plant", {"level": 62})


async def test_the_editor_reads_the_version_the_widget_draws(
    hass: HomeAssistant, fake_client: FakeAiviClient, hass_ws_client
) -> None:
    entry = await setup_plant(hass)
    ws = await hass_ws_client(hass)
    ask = {
        "type": "aivi/custom_template",
        "entry_id": entry.entry_id,
        "slug": "plant",
    }

    pin(fake_client, "ver_2")
    msg = await ws_call(ws, ask)
    assert msg["success"]
    result = msg["result"]
    assert result["offline"] is False
    assert result["custom"]["version_id"] == "ver_2"
    assert [f["key"] for f in result["template"]["fields"]] == ["level", "tap_url"]
    assert {e["type"] for e in result["template"]["inputs"]} == {
        "toggle_on",
        "toggle_off",
        "pressed",
    }

    # Preview and save carry the version the editor read.
    msg = await ws_call(
        ws,
        {
            "type": "aivi/preview",
            "template": "custom",
            "bindings": {"level": 7},
            "custom": result["custom"],
        },
    )
    assert msg["result"]["content"] == {"level": 7}

    # While Aivi is unreachable, the binding's own version answers.
    fake_client.reachable = False
    msg = await ws_call(ws, ask)
    assert msg["result"]["offline"] is True
    assert msg["result"]["custom"]["version_id"] == "ver_1"
    msg = await ws_call(ws, {**ask, "slug": "fern"})
    assert msg["error"]["code"] == "cannot_connect"


def _held_back(fake: FakeAiviClient, slug: str = "plant") -> None:
    fake.pin_errors["widget", slug] = AiviNotFoundError(code="version_unavailable")


@pytest.mark.parametrize(
    ("setup", "code"),
    [
        (lambda fake: fake.pinned.clear(), "not_custom"),
        (lambda fake: setattr(fake, "no_templates", True), "unsupported"),
        (
            lambda fake: fake.pin_errors.update(
                {("widget", "plant"): AiviRemovedError(code="template_removed")}
            ),
            "removed",
        ),
        (
            lambda fake: fake.pin_errors.update(
                {("widget", "plant"): AiviNotFoundError("Widget not found")}
            ),
            "gone",
        ),
    ],
)
async def test_the_editor_says_why_a_version_cannot_be_read(
    hass: HomeAssistant, fake_client: FakeAiviClient, hass_ws_client, setup, code
) -> None:
    entry = await setup_plant(hass)
    setup(fake_client)
    ws = await hass_ws_client(hass)

    msg = await ws_call(
        ws,
        {"type": "aivi/custom_template", "entry_id": entry.entry_id, "slug": "plant"},
    )

    assert msg["error"]["code"] == code


async def test_the_editor_shows_the_saved_version_while_one_is_held_back(
    hass: HomeAssistant, fake_client: FakeAiviClient, hass_ws_client
) -> None:
    entry = await setup_plant(hass)
    _held_back(fake_client)
    ws = await hass_ws_client(hass)
    ask = {"type": "aivi/custom_template", "entry_id": entry.entry_id, "slug": "plant"}

    msg = await ws_call(ws, ask)
    assert msg["result"]["offline"] is True
    assert msg["result"]["custom"]["version_id"] == "ver_1"

    # Nothing saved to show: it says why.
    _held_back(fake_client, "fern")
    msg = await ws_call(ws, {**ask, "slug": "fern"})
    assert msg["error"]["code"] == "unavailable"


async def test_an_edit_without_a_version_keeps_the_stored_one(
    hass: HomeAssistant, fake_client: FakeAiviClient, hass_ws_client
) -> None:
    entry = await setup_plant(hass)
    subentry_id = plant_subentry_id(entry)
    ws = await hass_ws_client(hass)
    save = {
        "type": "aivi/save",
        "entry_id": entry.entry_id,
        "subentry_id": subentry_id,
        "slug": "plant",
        "name": "Plant",
        "template": "custom",
        "bindings": {"moisture": 30},
    }

    assert (await ws_call(ws, save))["success"]
    await hass.async_block_till_done()
    assert record_of(entry.subentries[subentry_id].data) == record()
    assert fake_client.last_push == ("plant", {"moisture": 30})

    # A value the version refuses is not stored.
    msg = await ws_call(ws, {**save, "bindings": {"moisture": 300}})
    assert not msg["success"]
    assert "at most 100" in msg["error"]["message"]

    # A new binding needs the version it is for.
    new = {k: v for k, v in save.items() if k != "subentry_id"}
    msg = await ws_call(ws, {**new, "slug": "fern"})
    assert msg["error"]["code"] == "not_found"


async def test_a_press_reads_in_the_logbook_by_the_widgets_name(
    hass: HomeAssistant,
) -> None:
    await setup_plant(hass)

    assert describe_press(
        hass, {"slug": "plant", "action": "water", "action_kind": "button"}
    ) == {"name": "Plant", "message": "water pressed"}
    assert describe_press(
        hass,
        {"slug": "plant", "action": "lamp", "action_kind": "toggle", "value": True},
    ) == {"name": "Plant", "message": "lamp turned on from the widget"}
