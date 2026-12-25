"""Tests of the configuration from the user interface."""

import aiohttp
import pytest

from custom_components.clip_detect.const import DEFAULTS, DOMAIN
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType

from .conftest import DETECTION, SERVER, answer


async def test_user(hass, media_folder, aioclient_mock):
    """The server is tried, then the entry is created with default options."""
    aioclient_mock.post(DETECTION, json=answer())
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"url": SERVER}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"] == DEFAULTS
    assert result["result"].state is ConfigEntryState.LOADED
    assert len(aioclient_mock.mock_calls) == 1

    again = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert again["type"] is FlowResultType.ABORT
    assert again["reason"] == "single_instance_allowed"


@pytest.mark.parametrize(
    ("url", "reply", "errors"),
    [
        (SERVER, {"exc": aiohttp.ClientError()}, {"base": "cannot_connect"}),
        (SERVER, {"exc": TimeoutError()}, {"base": "cannot_connect"}),
        (SERVER, {"status": 404}, {"base": "invalid_answer"}),
        (SERVER, {"text": "<html>"}, {"base": "invalid_answer"}),
        (SERVER, {"json": {"hello": 1}}, {"base": "invalid_answer"}),
        (SERVER, {"json": {"success": False}}, {"base": "invalid_answer"}),
        ("detector", {"json": {}}, {"url": "invalid_url"}),
        ("ftp://detector", {"json": {}}, {"url": "invalid_url"}),
    ],
)
async def test_user_errors(hass, media_folder, aioclient_mock, url, reply, errors):
    """Every problem is shown, and can be corrected."""
    aioclient_mock.post(DETECTION, **reply)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data={"url": url}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == errors
    aioclient_mock.clear_requests()
    aioclient_mock.post(DETECTION, json=answer())
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"url": SERVER}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_reconfigure(hass, entry, aioclient_mock):
    """The server can be changed."""
    aioclient_mock.post("http://new.test/v1/vision/detection", json=answer())
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"url": "http://new.test/", "api_key": "secret"}
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {"url": "http://new.test/", "api_key": "secret"}
    assert entry.state is ConfigEntryState.LOADED


async def test_options(hass, entry):
    """Options are stored; a folder outside media is refused."""
    result = await hass.config_entries.options.async_init(entry.entry_id)
    wrong = await hass.config_entries.options.async_configure(
        result["flow_id"], DEFAULTS | {"folder": "../www"}
    )
    assert wrong["errors"] == {"folder": "invalid_folder"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], DEFAULTS | {"confidence": 65, "objects": []}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["confidence"] == 65
    assert entry.options["objects"] == []
    assert entry.state is ConfigEntryState.LOADED


async def test_camera(hass, entry):
    """A camera can be added once and then changed."""

    async def start():
        return await hass.config_entries.subentries.async_init(
            (entry.entry_id, "camera"), context={"source": SOURCE_USER}
        )

    async def send(flow, data):
        return await hass.config_entries.subentries.async_configure(
            flow["flow_id"], data
        )

    flow = await start()
    wrong = await send(flow, {"entity_id": "camera.door", "ignore_zones": ["1,2,3"]})
    assert wrong["errors"] == {"ignore_zones": "invalid_zone"}
    done = await send(flow, {"entity_id": "camera.door", "ignore_zones": ["0,0,9,9"]})
    assert done["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    twice = await send(await start(), {"entity_id": "camera.door"})
    assert twice["errors"] == {"entity_id": "already_configured"}

    (subentry,) = entry.subentries.values()
    assert subentry.data == {"entity_id": "camera.door", "ignore_zones": ["0,0,9,9"]}
    flow = await entry.start_subentry_reconfigure_flow(hass, subentry.subentry_id)
    done = await send(flow, {"entity_id": "camera.door", "confidence": 70})
    assert done["reason"] == "reconfigure_successful"
    (subentry,) = entry.subentries.values()
    assert subentry.data == {"entity_id": "camera.door", "confidence": 70}
