"""Configuration of Clip Detect from the user interface."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from yarl import URL

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_API_KEY, CONF_ENTITY_ID, CONF_URL
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import selector

from .const import (
    COMMON_OBJECTS,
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
    DEFAULTS,
    DOMAIN,
    SAVE_MODES,
    SUBENTRY_CAMERA,
)
from .detector import Detector
from .errors import ClipDetectError
from .zones import parse_zone

SERVER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_URL): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.URL)
        ),
        vol.Optional(CONF_API_KEY): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
        ),
    }
)


def _number(low: float, high: float, step: float, unit: str) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=low,
            max=high,
            step=step,
            unit_of_measurement=unit,
            mode=selector.NumberSelectorMode.BOX,
        )
    )


OBJECTS_SELECTOR = selector.SelectSelector(
    selector.SelectSelectorConfig(
        options=COMMON_OBJECTS,
        multiple=True,
        custom_value=True,
        translation_key=CONF_OBJECTS,
        mode=selector.SelectSelectorMode.DROPDOWN,
    )
)
PERCENT_SELECTOR = _number(10, 100, 1, "%")

OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_OBJECTS, default=[]): OBJECTS_SELECTOR,
        vol.Required(CONF_CONFIDENCE): PERCENT_SELECTOR,
        vol.Required(CONF_STOP_CONFIDENCE): PERCENT_SELECTOR,
        vol.Required(CONF_FRAME_RATE): _number(0.1, 10, 0.1, "fps"),
        vol.Required(CONF_FRAME_WIDTH): _number(320, 3840, 10, "px"),
        vol.Required(CONF_ANNOTATE): selector.BooleanSelector(),
        vol.Required(CONF_SAVE): selector.SelectSelector(
            selector.SelectSelectorConfig(options=SAVE_MODES, translation_key=CONF_SAVE)
        ),
        vol.Required(CONF_FOLDER): selector.TextSelector(),
        vol.Required(CONF_RETENTION): _number(0, 365, 1, "d"),
    }
)
FOLDER = vol.Match(r"^[\w-]+(/[\w-]+)*$")

CAMERA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_ENTITY_ID): selector.EntitySelector(
            selector.EntitySelectorConfig(domain=["camera", "image"])
        ),
        vol.Optional(CONF_OBJECTS): OBJECTS_SELECTOR,
        vol.Optional(CONF_CONFIDENCE): PERCENT_SELECTOR,
        vol.Optional(CONF_STOP_CONFIDENCE): PERCENT_SELECTOR,
        vol.Optional(CONF_IGNORE_ZONES): selector.TextSelector(
            selector.TextSelectorConfig(multiple=True)
        ),
    }
)


async def _check(hass: HomeAssistant, data: Mapping[str, Any]) -> dict[str, str]:
    """Try the server and return the errors to show."""
    try:
        address = URL(cv.url(data[CONF_URL]))
    except vol.Invalid, ValueError:
        return {CONF_URL: "invalid_url"}
    if address.scheme not in ("http", "https"):
        return {CONF_URL: "invalid_url"}
    try:
        await Detector(hass, data[CONF_URL], data.get(CONF_API_KEY)).check()
    except ClipDetectError as err:
        unreachable = err.key == "server_unreachable"
        return {"base": "cannot_connect" if unreachable else "invalid_answer"}
    return {}


class ClipDetectConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ask for the server."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the general settings."""
        return ClipDetectOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return the settings of single cameras."""
        return {SUBENTRY_CAMERA: CameraFlow}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the first configuration."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await _check(self.hass, user_input)
            if not errors:
                return self.async_create_entry(
                    title="Clip Detect", data=user_input, options=dict(DEFAULTS)
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(SERVER_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the server."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await _check(self.hass, user_input)
            if not errors:
                # The update listener reloads the integration
                self.hass.config_entries.async_update_entry(entry, data=user_input)
                return self.async_abort(reason="reconfigure_successful")
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                SERVER_SCHEMA, user_input or entry.data
            ),
            errors=errors,
        )


class ClipDetectOptionsFlow(OptionsFlow):
    """General settings."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show and store the settings."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                FOLDER(user_input[CONF_FOLDER])
            except vol.Invalid:
                errors[CONF_FOLDER] = "invalid_folder"
            else:
                user_input[CONF_FRAME_WIDTH] = int(user_input[CONF_FRAME_WIDTH])
                return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA, user_input or DEFAULTS | self.config_entry.options
            ),
            errors=errors,
        )


class CameraFlow(ConfigSubentryFlow):
    """Settings that differ for one camera."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Add a camera."""
        return await self._form("user", user_input, None)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Change a camera."""
        return await self._form(
            "reconfigure", user_input, self._get_reconfigure_subentry()
        )

    async def _form(
        self, step: str, user_input: dict[str, Any] | None, current: Any
    ) -> SubentryFlowResult:
        entry = self._get_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            entity_id = user_input[CONF_ENTITY_ID]
            if any(
                other.data[CONF_ENTITY_ID] == entity_id
                for other in entry.subentries.values()
                if current is None or other.subentry_id != current.subentry_id
            ):
                errors[CONF_ENTITY_ID] = "already_configured"
            zones = [z for z in user_input.get(CONF_IGNORE_ZONES, []) if z.strip()]
            try:
                for zone in zones:
                    parse_zone(zone)
            except vol.Invalid:
                errors[CONF_IGNORE_ZONES] = "invalid_zone"
            if not errors:
                data = {
                    key: value
                    for key, value in {**user_input, CONF_IGNORE_ZONES: zones}.items()
                    if value not in ([], None)
                }
                state = self.hass.states.get(entity_id)
                title = state.name if state else entity_id
                if current is None:
                    return self.async_create_entry(title=title, data=data)
                return self.async_update_and_abort(
                    entry, current, title=title, data=data
                )
        return self.async_show_form(
            step_id=step,
            data_schema=self.add_suggested_values_to_schema(
                CAMERA_SCHEMA, user_input or (current.data if current else {})
            ),
            errors=errors,
        )
