"""Actions of Clip Detect."""

from __future__ import annotations

from pathlib import Path

import voluptuous as vol

from homeassistant.components import camera, image
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import CONF_ENTITY_ID, CONF_PATH, CONF_URL
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from homeassistant.util import slugify

from . import media
from .analysis import Clip, Job, analyze_clip, analyze_image
from .const import (
    CONF_ANNOTATE,
    CONF_CONFIDENCE,
    CONF_FRAME_RATE,
    CONF_IGNORE_ZONES,
    CONF_OBJECTS,
    CONF_SAVE,
    CONF_STOP_CONFIDENCE,
    DEFAULTS,
    DOMAIN,
    SAVE_MODES,
    SUBENTRY_CAMERA,
)
from .errors import ClipDetectError
from .sources import arlo, find_clip
from .zones import parse_zone

CONF_MEDIA = "media_content_id"
CONF_SINCE = "since"
CONF_WAIT = "wait"

MAX_OBJECTS = 100
MAX_ZONES = 50

PERCENT = vol.All(vol.Coerce(float), vol.Range(10, 100))
COMMON = {
    vol.Optional(CONF_OBJECTS): vol.All(
        cv.ensure_list, vol.Length(max=MAX_OBJECTS), [cv.string]
    ),
    vol.Optional(CONF_CONFIDENCE): PERCENT,
    vol.Optional(CONF_IGNORE_ZONES): vol.All(
        cv.ensure_list, vol.Length(max=MAX_ZONES), [parse_zone]
    ),
    vol.Optional(CONF_ANNOTATE): cv.boolean,
    vol.Optional(CONF_SAVE): vol.In(SAVE_MODES),
}
CLIP = {
    **COMMON,
    vol.Optional(CONF_STOP_CONFIDENCE): PERCENT,
    vol.Optional(CONF_FRAME_RATE): vol.All(vol.Coerce(float), vol.Range(0.1, 10)),
}
ORIGIN = {
    vol.Exclusive(CONF_URL, "origin"): cv.url,
    vol.Exclusive(CONF_PATH, "origin"): cv.string,
    vol.Exclusive(CONF_MEDIA, "origin"): cv.string,
}
IMAGE_SCHEMA = vol.All(
    vol.Schema({vol.Optional(CONF_ENTITY_ID): cv.entity_id, **ORIGIN, **COMMON}),
    cv.has_at_least_one_key(CONF_ENTITY_ID, CONF_URL, CONF_PATH, CONF_MEDIA),
)
VIDEO_SCHEMA = vol.All(
    vol.Schema({vol.Optional(CONF_ENTITY_ID): cv.entity_id, **ORIGIN, **CLIP}),
    cv.has_at_least_one_key(CONF_URL, CONF_PATH, CONF_MEDIA),
)
RECORDING_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_ENTITY_ID): cv.entity_id,
        vol.Optional(CONF_SINCE): cv.datetime,
        vol.Optional(CONF_WAIT, default=90): vol.All(
            vol.Coerce(int), vol.Range(0, 300)
        ),
        **CLIP,
    }
)
IMOU_SCHEMA = vol.Schema({vol.Required(CONF_ENTITY_ID): cv.entity_id, **COMMON})


def _entry(hass: HomeAssistant) -> ConfigEntry:
    """Return the loaded configuration."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is ConfigEntryState.LOADED:
            return entry
    raise ClipDetectError("not_loaded")


def _job(entry: ConfigEntry, data: dict) -> Job:
    """Merge the settings: action first, then camera, then general ones."""
    entity_id = data.get(CONF_ENTITY_ID)
    settings = DEFAULTS | entry.options
    for subentry in entry.subentries.values():
        if (
            subentry.subentry_type == SUBENTRY_CAMERA
            and subentry.data[CONF_ENTITY_ID] == entity_id
        ):
            settings |= subentry.data
    settings |= data
    if entity_id:
        name = entity_id.split(".", 1)[1]
    elif path := data.get(CONF_PATH):
        name = slugify(Path(path).stem)
    else:
        name = "clip_detect"
    return Job(name[:80], settings)


async def _image_content(hass: HomeAssistant, data: dict) -> bytes:
    """Return the picture an action refers to."""
    origin: str | Path | None = data.get(CONF_URL)
    if identifier := data.get(CONF_MEDIA):
        origin = await media.resolve(hass, identifier)
    elif path := data.get(CONF_PATH):
        origin = await hass.async_add_executor_job(media.allowed_path, hass, path)
    if isinstance(origin, Path):
        return await hass.async_add_executor_job(media.read_image, origin)
    if origin:
        return await media.download_image(hass, origin)

    entity_id = data[CONF_ENTITY_ID]
    try:
        if entity_id.startswith("camera."):
            return (await camera.async_get_image(hass, entity_id, timeout=20)).content
        if entity_id.startswith("image."):
            return (await image.async_get_image(hass, entity_id, timeout=20)).content
    except HomeAssistantError as err:
        raise ClipDetectError("no_snapshot", entity=entity_id, error=err) from err
    raise ClipDetectError("unsupported_camera", entity=entity_id)


def _clip(hass: HomeAssistant, data: dict) -> Clip:
    """Return the clip an action refers to."""

    async def fetch(target: Path) -> None:
        origin: str | Path = data.get(CONF_URL, "")
        if identifier := data.get(CONF_MEDIA):
            origin = await media.resolve(hass, identifier)
        elif path := data.get(CONF_PATH):
            origin = await hass.async_add_executor_job(media.allowed_path, hass, path)
        if isinstance(origin, Path):
            await hass.async_add_executor_job(media.copy_video, origin, target)
        else:
            await media.download_video(hass, origin, target)

    return Clip(fetch, arlo.clip_start(data.get(CONF_URL, "")))


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""

    async def handle_image(call: ServiceCall) -> ServiceResponse:
        entry = _entry(hass)
        job = _job(entry, call.data)
        content = await _image_content(hass, call.data)
        return await analyze_image(hass, entry.runtime_data.detector, job, content)

    async def handle_video(call: ServiceCall) -> ServiceResponse:
        entry = _entry(hass)
        job = _job(entry, call.data)
        clip = _clip(hass, call.data)
        return await analyze_clip(hass, entry.runtime_data.detector, job, clip)

    async def handle_recording(call: ServiceCall) -> ServiceResponse:
        entry = _entry(hass)
        job = _job(entry, call.data)
        since = call.data.get(CONF_SINCE) or dt_util.now()
        if since.tzinfo is None:
            since = since.replace(tzinfo=dt_util.get_default_time_zone())
        # Only real cameras get a lock: locks are never thrown away
        if er.async_get(hass).async_get(call.data[CONF_ENTITY_ID]) is None:
            raise ClipDetectError(
                "unsupported_camera", entity=call.data[CONF_ENTITY_ID]
            )
        # Battery cameras serve one recording at a time
        async with entry.runtime_data.locks[call.data[CONF_ENTITY_ID]]:
            clip = await find_clip(
                hass, call.data[CONF_ENTITY_ID], since, call.data[CONF_WAIT]
            )
            return await analyze_clip(hass, entry.runtime_data.detector, job, clip)

    async def handle_imou(call: ServiceCall) -> ServiceResponse:
        entry = _entry(hass)
        job = _job(entry, call.data)
        runtime = entry.runtime_data
        content = await runtime.imou_alerts.picture(call.data[CONF_ENTITY_ID])
        return await analyze_image(hass, runtime.detector, job, content)

    for name, handler, schema in (
        ("analyze_image", handle_image, IMAGE_SCHEMA),
        ("analyze_video", handle_video, VIDEO_SCHEMA),
        ("analyze_recording", handle_recording, RECORDING_SCHEMA),
        ("analyze_imou_alert", handle_imou, IMOU_SCHEMA),
    ):
        hass.services.async_register(
            DOMAIN,
            name,
            handler,
            schema=schema,
            supports_response=SupportsResponse.OPTIONAL,
        )
