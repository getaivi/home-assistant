"""Which version of a custom template a widget or Live Activity draws, its
inputs read from Aivi, and what a stored binding becomes when the version
moves.

Aivi has no call that answers a resource's version directly: ``GET
/templates?owner=any`` lists the templates the account owns or draws, each
with the resources pinned to it (``pinned``). The version's document then
comes from the owner's view of the version for the account's own template,
any version; for someone else's template (from Discover or a link) only
its current release can be read, so a widget pinned to an older release of
it is set up once its owner updates it in the app.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from ..api import (
    AiviClient,
    AiviNotFoundError,
    TemplateItem,
    TemplatePin,
)
from ..sourcing import read_source
from .schema import InputSpec
from .template import CustomRecord


class Unreadable(StrEnum):
    """Why a custom resource's version can't be read."""

    #: Aivi lists no pin for the slug (it changed meanwhile).
    NOT_PINNED = "not_pinned"
    #: Someone else's template, pinned to a version other than its
    #: current release: update the widget in the Aivi app first.
    UPDATE_IN_APP = "update_in_app"
    #: Aivi answered that the version isn't there for this account.
    NOT_FOUND = "not_found"


@dataclass(frozen=True, slots=True)
class Pinned:
    """A custom resource, the template it draws and the version it pins."""

    item: TemplateItem
    pin: TemplatePin

    @property
    def readable(self) -> bool:
        """Whether the pinned version's document can be read."""
        return self.item.mine or self.pin.version_id == self.item.released_version_id

    @property
    def number(self) -> str | None:
        """The pinned version's number, when the listing says it."""
        if self.pin.version_id == self.item.released_version_id:
            return self.item.released_number
        return None

    def info(self) -> dict[str, Any]:
        """The resource's template as the panel lists it."""
        return {
            "template_id": self.item.id,
            "version_id": self.pin.version_id,
            "name": self.item.name,
            "number": self.number,
            "mine": self.item.mine,
            "update_available": self.item.update_available,
            "readable": self.readable,
        }


#: Custom resources by kind and slug.
type Pins = dict[tuple[str, str], Pinned]


async def async_pins(client: AiviClient) -> Pins:
    """Every custom resource of the account with its template and version.
    Raises the client's errors (``AiviNotFoundError`` from an Aivi API
    without custom templates)."""
    return {
        (pin.kind, pin.slug): Pinned(item, pin)
        for item in await client.list_templates()
        for pin in item.pins
    }


class UnreadableError(Exception):
    def __init__(self, reason: Unreadable) -> None:
        super().__init__(reason.value)
        self.reason = reason


async def async_record(client: AiviClient, pinned: Pinned | None) -> CustomRecord:
    """The record of a resource's pinned version, read from Aivi. Raises
    ``UnreadableError`` when it can't be read, and the client's other
    errors."""
    if pinned is None:
        raise UnreadableError(Unreadable.NOT_PINNED)
    if not pinned.readable:
        raise UnreadableError(Unreadable.UPDATE_IN_APP)
    item, pin = pinned.item, pinned.pin
    try:
        if item.mine:
            version = await client.get_template_version(item.id, pin.version_id)
        else:
            version = await client.get_template_source(pin.version_id)
    except AiviNotFoundError as err:
        raise UnreadableError(Unreadable.NOT_FOUND) from err
    return CustomRecord.from_document(
        version.document,
        template_id=item.id,
        version_id=pin.version_id,
        name=item.name,
        number=version.number or pinned.number,
    )


def is_bound(spec: InputSpec, bindings: Mapping[str, Any]) -> bool:
    """Whether a binding gives the input a value of its own: a source or
    a fixed value."""
    data = dict(bindings)
    if read_source(spec.name, data) is not None:
        return True
    fixed = data.get(spec.name)
    return fixed is not None and not (isinstance(fixed, str) and not fixed.strip())


def missing_inputs(
    specs: tuple[InputSpec, ...], bindings: Mapping[str, Any]
) -> list[str]:
    """The inputs a push must carry that the binding leaves unbound."""
    return [spec.name for spec in specs if spec.needed and not is_bound(spec, bindings)]


def _keys_of(name: str, bindings: Mapping[str, Any]) -> list[str]:
    return [key for key in bindings if key == name or key.startswith(f"{name}__")]


def migrate(
    record: CustomRecord, bindings: Mapping[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    """A binding made for another version, brought to ``record``'s: an
    input the new version renamed (``x-renamed-from``) keeps its binding
    under the new name, and bindings of inputs it no longer has are
    dropped. Returns the new bindings and the inputs the new version needs
    that they leave unbound (none: it runs as it is)."""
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
    kept = {key: value for key, value in out.items() if key.split("__")[0] in names}
    return kept, missing_inputs(specs, kept)
