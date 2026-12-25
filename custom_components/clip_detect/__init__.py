"""Clip Detect: finds people and objects in camera pictures and recordings."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from dataclasses import dataclass, field

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_KEY, CONF_URL
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN
from .detector import Detector
from .services import async_setup_services
from .sources.imou import EVENT_ALARM, ImouAlerts

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass
class Runtime:
    """What the actions need while the integration is loaded."""

    detector: Detector
    imou_alerts: ImouAlerts
    locks: defaultdict[str, asyncio.Lock] = field(
        default_factory=lambda: defaultdict(asyncio.Lock)
    )


type ClipDetectConfigEntry = ConfigEntry[Runtime]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ClipDetectConfigEntry) -> bool:
    """Prepare the client. The server is contacted only when needed."""
    alerts = ImouAlerts(hass)
    entry.runtime_data = Runtime(
        Detector(hass, entry.data[CONF_URL], entry.data.get(CONF_API_KEY)), alerts
    )
    entry.async_on_unload(hass.bus.async_listen(EVENT_ALARM, alerts.receive))
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: ClipDetectConfigEntry) -> None:
    """Apply changed settings."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ClipDetectConfigEntry) -> bool:
    """Nothing to stop: listeners are removed by Home Assistant."""
    return True
