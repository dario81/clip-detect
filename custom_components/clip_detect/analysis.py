"""Analysis of pictures and clips."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
import logging
from pathlib import Path
import shutil
import tempfile
import time

from homeassistant.core import HomeAssistant
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from . import media, storage
from .const import (
    CONF_ANNOTATE,
    CONF_CONFIDENCE,
    CONF_FOLDER,
    CONF_FRAME_RATE,
    CONF_FRAME_WIDTH,
    CONF_IGNORE_ZONES,
    CONF_OBJECTS,
    CONF_RETENTION,
    CONF_SAVE,
    CONF_STOP_CONFIDENCE,
    DOMAIN,
    SAVE_ALWAYS,
    SAVE_DETECTED,
)
from .detector import Detection, Detector
from .errors import RetryableError
from .zones import parse_zone

_LOGGER = logging.getLogger(__name__)

ATTEMPTS = 4
RETRY_PAUSE = 3  # s


@dataclass(slots=True)
class Clip:
    """A recording to analyze."""

    fetch: Callable[[Path], Awaitable[None]]
    start: datetime | None = None
    end: datetime | None = None


@dataclass(slots=True)
class Job:
    """What to look for, where, and what to keep."""

    name: str
    settings: dict
    started: float = field(default_factory=time.monotonic)

    @property
    def zones(self) -> list:
        """Return the zones to ignore."""
        return [parse_zone(zone) for zone in self.settings.get(CONF_IGNORE_ZONES, [])]

    @property
    def threshold(self) -> float:
        """Return the minimum score, 0-1."""
        return self.settings[CONF_CONFIDENCE] / 100


async def _object_names(hass: HomeAssistant) -> dict[str, str]:
    """Return the names of the objects in the language of Home Assistant."""
    texts = await async_get_translations(
        hass, hass.config.language, "selector", {DOMAIN}
    )
    prefix = f"component.{DOMAIN}.selector.objects.options."
    return {
        key.removeprefix(prefix): text
        for key, text in texts.items()
        if key.startswith(prefix)
    }


async def _finish(
    hass: HomeAssistant,
    job: Job,
    picture: Path,
    found: list[Detection],
    video: Path | None = None,
) -> dict:
    """Annotate and save, then return the common part of the response."""
    hits = [item for item in found if item.score >= job.threshold]
    if hits and job.settings[CONF_ANNOTATE]:
        names = await _object_names(hass)
        try:
            await hass.async_add_executor_job(media.annotate, picture, hits, names)
        except (OSError, ValueError) as err:
            _LOGGER.warning("Boxes not drawn: %s", err)

    image_file = video_file = None
    mode = job.settings[CONF_SAVE]
    if mode == SAVE_ALWAYS or (mode == SAVE_DETECTED and hits):
        folder = storage.folder_path(hass, job.settings[CONF_FOLDER])
        image_file, video_file = await hass.async_add_executor_job(
            storage.save, folder, job.name, dt_util.now(), picture, video
        )
        await hass.async_add_executor_job(
            storage.clean, folder, job.settings[CONF_RETENTION]
        )
    return {
        "detected": bool(hits),
        "label": found[0].label if found else None,
        "confidence": round(found[0].score * 100) if found else 0,
        "objects": [item.as_dict() for item in hits],
        "image": image_file,
        "video": video_file,
    }


async def analyze_image(
    hass: HomeAssistant, detector: Detector, job: Job, content: bytes
) -> dict:
    """Look for objects in a picture."""
    ready = time.monotonic()
    jpeg, found = await detector.detect(
        content, job.settings[CONF_OBJECTS], job.zones, job.threshold
    )
    folder = Path(await hass.async_add_executor_job(tempfile.mkdtemp, "", DOMAIN))
    try:
        picture = folder / "image.jpg"
        await hass.async_add_executor_job(picture.write_bytes, jpeg)
        result = await _finish(hass, job, picture, found)
    finally:
        await hass.async_add_executor_job(shutil.rmtree, folder, True)
    now = time.monotonic()
    result["timings"] = {
        "fetch": round(ready - job.started, 1),
        "analysis": round(now - ready, 1),
        "total": round(now - job.started, 1),
    }
    _LOGGER.debug("Picture of %s: %s", job.name, result)
    return result


async def analyze_clip(
    hass: HomeAssistant, detector: Detector, job: Job, clip: Clip
) -> dict:
    """Look for objects in the frames of a clip and keep the best one."""
    found_at = time.monotonic()
    folder = Path(await hass.async_add_executor_job(tempfile.mkdtemp, "", DOMAIN))
    try:
        source = folder / "clip"
        attempt = 1
        while True:
            try:
                await clip.fetch(source)
                break
            except RetryableError as err:
                if attempt == ATTEMPTS:
                    raise
                _LOGGER.debug("Clip of %s, attempt %s: %s", job.name, attempt, err)
            attempt += 1
            await asyncio.sleep(RETRY_PAUSE)
        fetched = time.monotonic()

        rate = job.settings[CONF_FRAME_RATE]
        frames = await media.extract_frames(
            hass, source, folder, rate, job.settings[CONF_FRAME_WIDTH]
        )
        zones = job.zones
        best_index, best_found, best_score = 0, [], -1.0
        analyzed = 0
        previous = b""
        for index, frame in enumerate(frames):
            content = await hass.async_add_executor_job(frame.read_bytes)
            if content == previous:
                continue  # repeated frame: the recording has a pause
            previous = content
            _, found = await detector.detect(
                content, job.settings[CONF_OBJECTS], zones, job.threshold
            )
            analyzed += 1
            score = found[0].score if found else 0.0
            if score > best_score:
                best_index, best_found, best_score = index, found, score
            if score * 100 >= max(
                job.settings[CONF_STOP_CONFIDENCE], job.settings[CONF_CONFIDENCE]
            ):
                break
        video = await media.make_playable(hass, source, folder)
        result = await _finish(hass, job, frames[best_index], best_found, video)
    finally:
        await hass.async_add_executor_job(shutil.rmtree, folder, True)

    now = time.monotonic()
    result |= {
        "second": round(best_index / rate, 1),
        "frames": len(frames),
        "analyzed": analyzed,
        "clip_start": clip.start.isoformat() if clip.start else None,
        "clip_end": clip.end.isoformat() if clip.end else None,
        "timings": {
            "wait": round(found_at - job.started, 1),
            "fetch": round(fetched - found_at, 1),
            "attempts": attempt,
            "analysis": round(now - fetched, 1),
            "total": round(now - job.started, 1),
        },
    }
    _LOGGER.debug("Clip of %s: %s", job.name, result)
    return result
