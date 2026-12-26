"""Imou cameras, through the official imou_life integration."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import logging
from pathlib import Path
import time

from homeassistant.components import media_source
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from ..analysis import Clip
from ..errors import ClipDetectError, RetryableError
from ..media import download_image, download_video, resolve
from .imou_picture import UnreadablePicture, open_picture

_LOGGER = logging.getLogger(__name__)

PLATFORM = "imou_life"
EVENT_ALARM = "imou_life_alarm"

FIRST_WAIT = 12  # s: a recording is never listed sooner
LIST_PAUSE = 8  # s between readings of the list, which Imou limits
ALERT_WAIT = 5  # s: the alert comes together with the motion sensor
ALERT_AGE = 30  # s: an older alert belongs to another movement
MAX_ADDRESS = 4096  # characters
PICTURE_WAIT = 20  # s: the picture is uploaded shortly after the alert


def _device(entry: er.RegistryEntry | None) -> tuple[str, str]:
    """Return serial number and channel of the camera."""
    if entry is None or entry.platform != PLATFORM or not entry.config_entry_id:
        raise ClipDetectError("not_imou")
    serial, _, channel = entry.unique_id.rsplit("$", 1)[0].rpartition("_")
    if not serial:
        raise ClipDetectError("not_imou")
    return serial, channel


class ImouAlerts:
    """The last alert with a picture of every camera."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Start empty."""
        self._hass = hass
        self._last: dict[str, tuple[float, str]] = {}
        self._news = asyncio.Condition()

    async def receive(self, event: Event) -> None:
        """Take note of the address of the attached picture."""
        try:
            from pyimouapi2.push import alarm_picture_url  # noqa: PLC0415
        except ImportError:
            _LOGGER.warning("This version of imou_life does not expose alert pictures")
            return
        raw = event.data.get("raw")
        address = alarm_picture_url(raw) if isinstance(raw, dict) else None
        if not isinstance(address, str) or not 0 < len(address) <= MAX_ADDRESS:
            _LOGGER.debug("Imou alert without a picture")
            return
        now = time.monotonic()
        async with self._news:
            self._last = {
                serial: alert
                for serial, alert in self._last.items()
                if now - alert[0] < ALERT_AGE
            }
            self._last[str(event.data.get("device_id"))[:100]] = (now, address)
            self._news.notify_all()

    async def _recent(self, serial: str) -> str:
        def ready() -> bool:
            alert = self._last.get(serial)
            return alert is not None and time.monotonic() - alert[0] < ALERT_AGE

        try:
            async with asyncio.timeout(ALERT_WAIT), self._news:
                await self._news.wait_for(ready)
        except TimeoutError as err:
            raise ClipDetectError("no_alert") from err
        return self._last[serial][1]

    async def picture(self, entity_id: str) -> bytes:
        """Return the picture taken by the camera at the last alert."""
        entry = er.async_get(self._hass).async_get(entity_id)
        serial, _ = _device(entry)
        address = await self._recent(serial)
        deadline = time.monotonic() + PICTURE_WAIT
        while True:
            try:
                packet = await download_image(self._hass, address, remote=True)
                if packet:
                    break
            except RetryableError:
                if time.monotonic() + 1 > deadline:
                    raise
            if time.monotonic() + 1 > deadline:
                raise ClipDetectError("no_alert")
            await asyncio.sleep(1)

        owner = self._hass.config_entries.async_get_entry(entry.config_entry_id)
        passwords = getattr(
            getattr(owner, "runtime_data", None), "picture_passwords", None
        )
        try:
            return await self._hass.async_add_executor_job(
                open_picture, packet, serial, (passwords or {}).get(serial)
            )
        except UnreadablePicture as err:
            raise ClipDetectError("unreadable_picture", error=err) from err


async def find_clip(
    hass: HomeAssistant, entry: er.RegistryEntry, since: datetime, wait: int
) -> Clip:
    """Wait until the camera lists the recording of that moment."""
    serial, channel = _device(entry)
    since = dt_util.as_local(since)
    local = since.replace(tzinfo=None)
    deadline = time.monotonic() + wait
    passed = (dt_util.now() - since).total_seconds()
    if 0 <= passed < FIRST_WAIT:
        await asyncio.sleep(min(FIRST_WAIT - passed, wait))
    while True:
        failure: HomeAssistantError | None = None
        try:
            day = await media_source.async_browse_media(
                hass,
                f"media-source://{PLATFORM}/entry:{entry.config_entry_id}"
                f"|cam:{serial}:{channel}|local"
                f"|month:{local:%Y-%m}|day:{local:%d}",
            )
        except HomeAssistantError as err:
            failure = err
        else:
            choices = []
            for child in day.children or []:
                parts = child.media_content_id.split("/", 3)[-1].split("|")
                if len(parts) < 7 or parts[0] != "play":
                    continue
                try:
                    start = datetime.fromisoformat(parts[5])
                    end = datetime.fromisoformat(parts[6])
                except ValueError:
                    continue
                if end >= local - timedelta(seconds=5) and start <= local + timedelta(
                    seconds=30
                ):
                    distance = abs((start - local).total_seconds())
                    choices.append((distance, child.media_content_id, start, end))
            if choices:
                _, identifier, start, end = min(choices)
                return _clip(hass, identifier, start, end)
        if time.monotonic() + LIST_PAUSE > deadline:
            if failure:
                raise ClipDetectError("list_unavailable", error=failure) from failure
            raise ClipDetectError("no_recording")
        await asyncio.sleep(LIST_PAUSE)


def _clip(hass: HomeAssistant, identifier: str, start: datetime, end: datetime) -> Clip:
    async def fetch(target: Path) -> None:
        # The address expires: ask for a new one at every attempt
        address = await resolve(hass, identifier)
        await download_video(hass, str(address), target, (end - start).total_seconds())

    zone = dt_util.get_default_time_zone()
    return Clip(fetch, start.replace(tzinfo=zone), end.replace(tzinfo=zone))
