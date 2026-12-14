"""Custom templates: widgets and Live Activities drawn from a template
their owner wrote, or added from Discover, instead of a built-in one.

A custom template declares its own ``inputs`` (a JSON Schema subset) and
``actions``. The integration feeds one like a built-in template: each
input is a field of the binding (``template``), the version a resource
pins and its inputs are read from Aivi (``pins``), and a binding follows
its resource to a new version by itself when its bindings still fit
(``pins.migrate``).

The package splits by concern: ``schema`` (the inputs and actions of a
template document), ``coerce`` (a reading or a fixed value as an input
takes it), ``template`` (a version as a ``TemplateDef``) and ``pins``
(which version a resource draws, and what a binding becomes when it
moves).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.core import HomeAssistant

from ..const import CONF_TEMPLATE
from ..templates import TemplateDef, registry_for
from .template import (
    CONF_CUSTOM,
    CUSTOM_TEMPLATE,
    CustomRecord,
    InputBlock,
    custom_template,
    record_of,
)


def is_custom(data: Mapping[str, Any]) -> bool:
    """Whether a binding's subentry data feeds a custom template."""
    return bool(data.get(CONF_TEMPLATE) == CUSTOM_TEMPLATE)


def template_for(
    hass: HomeAssistant, kind: str, data: Mapping[str, Any]
) -> TemplateDef | None:
    """The template a binding's subentry data runs: a built-in one by its
    slug, or a custom one from its stored record. ``None`` when this
    version can't run it."""
    if is_custom(data):
        record = record_of(data)
        return custom_template(record) if record is not None else None
    return registry_for(hass, kind).get(str(data.get(CONF_TEMPLATE)))


__all__ = [
    "CONF_CUSTOM",
    "CUSTOM_TEMPLATE",
    "CustomRecord",
    "InputBlock",
    "custom_template",
    "is_custom",
    "record_of",
    "template_for",
]
