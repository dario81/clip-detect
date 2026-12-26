"""Arlo cameras, through the hass-aarlo integration."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from ..analysis import Clip
from ..errors import ClipDetectError
from ..media import download_video


def clip_start(address: str) -> datetime | None:
    """Arlo names the file after its start, in milliseconds."""
    moment = re.search(r"/(\d{13})\.mp4", address)
    if not moment:
        return None
    return dt_util.as_local(dt_util.utc_from_timestamp(int(moment.group(1)) / 1000))


async def find_clip(
    hass: HomeAssistant, entry: er.RegistryEntry, since: datetime, wait: int
) -> Clip:
    """Return the last recording; Arlo announces it when it is ready."""
    state = hass.states.get(entry.entity_id)
    address = state and state.attributes.get("last_video")
    if not address:
        raise ClipDetectError("no_recording")

    async def fetch(target: Path) -> None:
        await download_video(hass, str(address), target, remote=True)

    return Clip(fetch, clip_start(address))
