"""Shared fixtures."""

import io
from ipaddress import ip_address
from pathlib import Path
import subprocess
from unittest.mock import patch

import imageio_ffmpeg
from PIL import Image
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.clip_detect.const import DEFAULTS, DOMAIN
from homeassistant.setup import async_setup_component

SERVER = "http://detector.test:32168"
DETECTION = f"{SERVER}/v1/vision/detection"


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations):
    """Let Home Assistant load the integration."""


@pytest.fixture(autouse=True)
def _ffmpeg():
    """Use the ffmpeg that comes with the test requirements."""
    with patch(
        "homeassistant.components.ffmpeg.FFmpegManager.binary",
        imageio_ffmpeg.get_ffmpeg_exe(),
    ):
        yield


@pytest.fixture(autouse=True)
def _names():
    """Resolve names without a network: those ending in .home are local."""

    async def addresses(hass, host):
        if host.endswith(".home"):
            return [ip_address("192.168.1.9")]
        try:
            return [ip_address(host)]
        except ValueError:
            return [ip_address("93.184.216.34")]

    with patch("custom_components.clip_detect.media._addresses", addresses):
        yield


def prediction(label="person", confidence=0.9, box=(10, 20, 100, 200)):
    """Return a prediction as the servers send it."""
    keys = ("x_min", "y_min", "x_max", "y_max")
    return {
        "label": label,
        "confidence": confidence,
        **dict(zip(keys, box, strict=True)),
    }


def answer(*predictions):
    """Return a whole answer."""
    return {"success": True, "predictions": list(predictions)}


def picture(size=(640, 480), kind="JPEG"):
    """Return an encoded picture."""
    output = io.BytesIO()
    Image.new("RGB", size, (90, 120, 150)).save(output, kind)
    return output.getvalue()


@pytest.fixture(scope="session")
def clip(tmp_path_factory) -> Path:
    """Return a five second clip."""
    file = tmp_path_factory.mktemp("clip") / "clip.mp4"
    subprocess.run(
        [
            *(imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-f", "lavfi"),
            *("-i", "testsrc=duration=5:size=640x360:rate=10"),
            *("-c:v", "libx264", "-pix_fmt", "yuv420p", str(file)),
        ],
        check=True,
    )
    return file


@pytest.fixture
def media_folder(hass, tmp_path) -> Path:
    """Give Home Assistant a media folder."""
    hass.config.media_dirs = {"local": str(tmp_path)}
    hass.config.allowlist_external_dirs = {str(tmp_path)}
    return tmp_path


@pytest.fixture
async def entry(hass, media_folder) -> MockConfigEntry:
    """Set up the integration."""
    item = MockConfigEntry(
        domain=DOMAIN, data={"url": SERVER}, options=dict(DEFAULTS), title="Clip Detect"
    )
    item.add_to_hass(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    return item
