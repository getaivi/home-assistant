"""Which version of a custom template a widget or Live Activity draws, read
from Aivi, and what a stored binding becomes when the version moves.

``GET /widgets/{slug}/template`` (and ``/activities/...``) answers the
version a resource pins with its template document, whoever's template it
is and whichever version: one call per resource, with an API token.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
from enum import StrEnum
from typing import Any, Final

from ..api import (
    AiviClient,
    AiviError,
    AiviNoSuchCallError,
    AiviNotCustomError,
    AiviNotFoundError,
    AiviRemovedError,
    AiviSubscriptionError,
    AiviUnavailableError,
    PinnedTemplate,
)
from .nested import bound, top_name
from .schema import InputSpec
from .template import CustomRecord

#: How many pinned versions are read at once for a listing.
CONCURRENCY: Final = 4


class Unreadable(StrEnum):
    """Why a custom resource's version can't be read."""

    #: Aivi says the resource draws no custom template (it changed
    #: meanwhile).
    NOT_CUSTOM = "not_custom"
    #: The resource is gone from Aivi (deleted meanwhile).
    GONE = "gone"
    #: Someone else's version Aivi holds back for now (quarantine), or
    #: custom templates switched off for a while: nothing to follow yet.
    UNAVAILABLE = "unavailable"
    #: Someone else's template was taken down.
    REMOVED = "removed"
    #: An Aivi API without the call.
    UNSUPPORTED = "unsupported"
    #: Aivi could not be asked.
    CANNOT_CONNECT = "cannot_connect"


#: What a stored binding does when its resource's version can't be read:
#: it runs on the version it stores, or it stops until the panel saves it
#: again (a resource that moved to a version its bindings don't fit stops
#: too). The answers to ``GET /{widgets,activities}/{slug}/template`` and
#: the reason the panel shows for each:
#:
#: ======================================  ==============  ============
#: Answer                                  Reason          A binding
#: ======================================  ==============  ============
#: 404 ``not_custom_template``             not_custom      stops
#: 404 ``version_unavailable``             unavailable     runs
#: 503 ``rendering_disabled``              unavailable     runs
#: 410 ``template_removed``                removed         stops
#: 404 ``{"detail": "Not Found"}``         unsupported     runs
#: other 404 (no such widget or activity)  gone            runs
#: unreachable, any other 503              cannot_connect  runs
#: ======================================  ==============  ============
#:
#: A gone resource's removal is handled as for any widget; an Aivi API
#: without the call is an older one, or one rolled back.
KEEPS_RUNNING: Final = frozenset(
    {
        Unreadable.CANNOT_CONNECT,
        Unreadable.UNSUPPORTED,
        Unreadable.UNAVAILABLE,
        Unreadable.GONE,
    }
)


class UnreadableError(Exception):
    def __init__(self, reason: Unreadable) -> None:
        super().__init__(reason.value)
        self.reason = reason


def record_from(pinned: PinnedTemplate) -> CustomRecord:
    """The record a binding stores for a pinned version. Its name is
    empty when Aivi does not say it: the panel then names it by its
    version alone."""
    return CustomRecord.from_document(
        pinned.document,
        template_id=pinned.template_id,
        version_id=pinned.version_id,
        name=pinned.name or "",
        number=pinned.number,
        hash=pinned.hash,
    )


async def async_record(client: AiviClient, kind: str, slug: str) -> CustomRecord:
    """The record of the version ``slug`` pins now, read from Aivi.
    Raises ``UnreadableError`` when Aivi says it can't be read, and the
    client's other errors (a subscription that ended among them)."""
    try:
        pinned = await client.get_pinned_template(kind, slug)
    except AiviNotCustomError as err:
        raise UnreadableError(Unreadable.NOT_CUSTOM) from err
    except AiviNoSuchCallError as err:
        raise UnreadableError(Unreadable.UNSUPPORTED) from err
    except AiviNotFoundError as err:
        reason = (
            Unreadable.UNAVAILABLE
            if err.code == "version_unavailable"
            else Unreadable.GONE
        )
        raise UnreadableError(reason) from err
    except AiviRemovedError as err:
        raise UnreadableError(Unreadable.REMOVED) from err
    except AiviUnavailableError as err:
        if err.code != "rendering_disabled":
            raise
        raise UnreadableError(Unreadable.UNAVAILABLE) from err
    return record_from(pinned)


#: The records of a listing's custom resources by slug, or why each can't
#: be read.
type Pins = dict[str, CustomRecord | Unreadable]


async def async_pins(client: AiviClient, kind: str, slugs: Iterable[str]) -> Pins:
    """The pinned versions of a listing's custom resources (by slug),
    read a few at a time. A resource that can't be read says why; a
    subscription that ended raises."""
    gate = asyncio.Semaphore(CONCURRENCY)

    async def one(slug: str) -> CustomRecord | Unreadable:
        async with gate:
            try:
                return await async_record(client, kind, slug)
            except UnreadableError as err:
                return err.reason
            except AiviSubscriptionError:
                raise
            except AiviError:
                return Unreadable.CANNOT_CONNECT

    listed = list(dict.fromkeys(slugs))
    found = await asyncio.gather(*(one(slug) for slug in listed))
    return dict(zip(listed, found, strict=True))


def info(record: CustomRecord | Unreadable) -> dict[str, Any]:
    """A listed resource's template as the panel shows it: its version,
    or why it can't be read (``reason``)."""
    if isinstance(record, Unreadable):
        return {"reason": record.value}
    return {
        "template_id": record.template_id,
        "version_id": record.version_id,
        "name": record.name,
        "number": record.number,
    }


def missing_inputs(
    specs: tuple[InputSpec, ...], bindings: Mapping[str, Any]
) -> list[str]:
    """The inputs a push must carry that the binding leaves unbound."""
    data = dict(bindings)
    return [
        spec.name for spec in specs if spec.needed and not bound(spec, spec.name, data)
    ]


def _keys_of(name: str, bindings: Mapping[str, Any]) -> list[str]:
    return [key for key in bindings if top_name(key) == name]


def migrate(
    record: CustomRecord, bindings: Mapping[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    """A binding made for another version, brought to ``record``'s: an
    input the new version renamed (``x-renamed-from``) keeps its binding
    under the new name, nested properties included, and bindings of inputs
    it no longer has are dropped. Returns the new bindings and the inputs
    the new version needs that they leave unbound (none: it runs as it
    is)."""
    specs = record.specs
    out = dict(bindings)
    for spec in specs:
        if _keys_of(spec.name, out):
            continue
        former = next((old for old in spec.renamed_from if _keys_of(old, out)), None)
        if former is None:
            continue
        for key in _keys_of(former, out):
            out[spec.name + key[len(former) :]] = out.pop(key)
    names = {spec.name for spec in specs} | {"tap_url"}
    kept = {key: value for key, value in out.items() if top_name(key) in names}
    return kept, missing_inputs(specs, kept)
