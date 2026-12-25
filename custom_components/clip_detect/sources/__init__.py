"""Recordings of specific camera integrations.

A source is a function that waits for the recording of a camera and returns a
Clip. To support another integration, add a module and list its platform here.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from ..analysis import Clip
from ..errors import ClipDetectError
from . import arlo, imou

type Source = Callable[
    [HomeAssistant, er.RegistryEntry, datetime, int], Awaitable[Clip]
]

SOURCES: dict[str, Source] = {
    "aarlo": arlo.find_clip,
    "imou_life": imou.find_clip,
}


async def find_clip(
    hass: HomeAssistant, entity_id: str, since: datetime, wait: int
) -> Clip:
    """Return the recording of a camera around the given moment."""
    entry = er.async_get(hass).async_get(entity_id)
    if entry is None or entry.platform not in SOURCES:
        raise ClipDetectError("unsupported_camera", entity=entity_id)
    return await SOURCES[entry.platform](hass, entry, since, wait)
