"""Tests of the ready-made automations."""

from pathlib import Path
import shutil
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from homeassistant.core import SupportsResponse
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

FOLDER = Path(__file__).parent.parent / "blueprints"


@pytest.fixture
def config_folder(hass, tmp_path):
    """Put the blueprints where Home Assistant looks for them."""
    shutil.copytree(FOLDER, tmp_path / "blueprints")
    hass.config.config_dir = str(tmp_path)


def action(hass, name, response):
    """Replace an action of the integration."""
    return async_mock_service(
        hass,
        "clip_detect",
        name,
        supports_response=SupportsResponse.OPTIONAL,
        response=response,
    )


async def automation(hass, name, **inputs):
    """Create an automation from a blueprint."""
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "alias": "x",
                "use_blueprint": {"path": f"clip_detect/{name}.yaml", "input": inputs},
            }
        },
    )
    await hass.async_block_till_done()
    assert hass.states.get("automation.x").state == "on"


def say(name, template):
    """Return an action that records a value."""
    return [{"action": f"test.{name}", "data": {"value": template}}]


async def test_snapshot(hass, config_folder):
    """Actions run only when something is found."""
    response = {"detected": True, "image": "/media/a.jpg"}
    action(hass, "analyze_image", response)
    said = async_mock_service(hass, "test", "say")
    await automation(
        hass,
        "snapshot",
        motion="binary_sensor.m",
        camera="camera.c",
        pause=0,
        actions=say("say", "{{ detection.image }}"),
    )
    for found in (True, False):
        response["detected"] = found
        hass.states.async_set("binary_sensor.m", "off")
        await hass.async_block_till_done()
        hass.states.async_set("binary_sensor.m", "on")
        await hass.async_block_till_done()
    assert [item.data["value"] for item in said] == ["/media/a.jpg"]


async def test_arlo(hass, config_folder):
    """Only new clips are analyzed, not renewed addresses."""
    calls = action(hass, "analyze_video", {"detected": True, "video": "v"})
    said = async_mock_service(hass, "test", "say")
    now = int(dt_util.utcnow().timestamp() * 1000)

    def clip(moment, sign):
        video = f"https://arlo.test/{moment}.mp4?s={sign}"
        hass.states.async_set("camera.c", "idle", {"last_video": video})
        return video

    clip(now - 90_000_000, 1)
    await automation(
        hass, "arlo", camera="camera.c", actions=say("say", "{{ detection.video }}")
    )
    clip(now - 90_000_000, 2)  # renewed
    await hass.async_block_till_done()
    clip(now - 80_000_000, 1)  # another one, but old
    await hass.async_block_till_done()
    assert not calls
    video = clip(now - 5000, 1)
    await hass.async_block_till_done()
    assert [item.data["url"] for item in calls] == [video]
    assert len(said) == 1


@pytest.mark.parametrize(
    ("picture", "recording", "images", "videos"),
    [
        (True, True, ["p"], ["v"]),
        (True, False, ["p"], ["v"]),
        (False, True, ["r"], ["v"]),
        (False, False, [], []),
    ],
)
async def test_imou(hass, config_folder, picture, recording, images, videos):
    """The picture is announced once, and the recording follows."""
    action(hass, "analyze_imou_alert", {"detected": picture, "image": "p"})
    saved = picture or recording
    calls = action(
        hass,
        "analyze_recording",
        {"detected": recording, "image": "r", "video": "v" if saved else None},
    )
    seen = async_mock_service(hass, "test", "picture")
    clips = async_mock_service(hass, "test", "clip")
    await automation(
        hass,
        "imou",
        motion="binary_sensor.m",
        camera="camera.c",
        pause=0,
        picture_actions=say("picture", "{{ detection.image }}"),
        clip_actions=say("clip", "{{ detection.video }}"),
    )
    hass.states.async_set("binary_sensor.m", "off")
    await hass.async_block_till_done()
    hass.states.async_set("binary_sensor.m", "on")
    await hass.async_block_till_done()
    assert [item.data["value"] for item in seen] == images
    assert [item.data["value"] for item in clips] == videos
    assert calls[0].data["save"] == ("always" if picture else "detected")


async def test_imou_failures(hass, config_folder):
    """If the recording fails after the picture, nothing is sent twice."""
    action(hass, "analyze_imou_alert", {"detected": True, "image": "p", "video": None})
    async_mock_service(
        hass,
        "clip_detect",
        "analyze_recording",
        supports_response=SupportsResponse.OPTIONAL,
        raise_exception=__import__(
            "homeassistant.exceptions", fromlist=["x"]
        ).HomeAssistantError("no"),
    )
    seen = async_mock_service(hass, "test", "picture")
    clips = async_mock_service(hass, "test", "clip")
    await automation(
        hass,
        "imou",
        motion="binary_sensor.m",
        camera="camera.c",
        pause=0,
        picture_actions=say("picture", "{{ detection.image }}"),
        clip_actions=say("clip", "x"),
    )
    hass.states.async_set("binary_sensor.m", "off")
    await hass.async_block_till_done()
    with patch("homeassistant.helpers.script._LOGGER"):
        hass.states.async_set("binary_sensor.m", "on")
        await hass.async_block_till_done()
    assert (len(seen), len(clips)) == (1, 0)
