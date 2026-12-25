"""Tests of the actions."""

import os
from pathlib import Path
import time
from types import MappingProxyType
from unittest.mock import patch

from PIL import Image
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMockResponse,
)
import voluptuous as vol

from custom_components.clip_detect import media, storage
from custom_components.clip_detect.const import DOMAIN
from custom_components.clip_detect.errors import ClipDetectError
from homeassistant.components.camera import Image as CameraImage
from homeassistant.config_entries import ConfigSubentry

from .conftest import DETECTION, answer, picture, prediction


async def call(hass, action, **data):
    """Call an action and return its response."""
    return await hass.services.async_call(
        DOMAIN, action, data, blocking=True, return_response=True
    )


async def test_image_file(hass, entry, media_folder, aioclient_mock):
    """A person is found, the picture is saved with a box."""
    (media_folder / "door.png").write_bytes(picture(kind="PNG"))
    aioclient_mock.post(DETECTION, json=answer(prediction(), prediction("car", 0.99)))
    result = await call(hass, "analyze_image", path=str(media_folder / "door.png"))
    assert result["detected"] is True
    assert (result["label"], result["confidence"]) == ("person", 90)
    assert result["objects"] == [
        {"label": "person", "confidence": 90, "box": [10, 20, 100, 200]}
    ]
    saved = Path(result["image"])
    assert saved.parent == media_folder / "clip_detect"
    assert saved.name.startswith("door_")
    with Image.open(saved) as image:
        assert image.getpixel((60, 20))[1] > 180  # green line


async def test_nothing_found_is_not_saved(hass, entry, media_folder, aioclient_mock):
    """By default only detections are saved, but the score is reported."""
    (media_folder / "a.jpg").write_bytes(picture())
    aioclient_mock.post(DETECTION, json=answer(prediction(confidence=0.4)))
    result = await call(hass, "analyze_image", path=str(media_folder / "a.jpg"))
    assert (result["detected"], result["confidence"]) == (False, 40)
    assert result["image"] is None
    result = await call(
        hass, "analyze_image", path=str(media_folder / "a.jpg"), save="always"
    )
    assert Path(result["image"]).is_file()


async def test_any_object_and_url(hass, entry, aioclient_mock):
    """An empty list of objects means anything."""
    aioclient_mock.get("http://nvr.test/a.jpg", content=picture())
    aioclient_mock.post(DETECTION, json=answer(prediction("zebra")))
    result = await call(
        hass, "analyze_image", url="http://nvr.test/a.jpg", objects=[], save="never"
    )
    assert (result["detected"], result["label"]) == (True, "zebra")
    assert result["image"] is None


async def test_precedence(hass, entry, aioclient_mock):
    """Action settings win over the camera's, which win over the general ones."""
    hass.config_entries.async_add_subentry(
        entry,
        ConfigSubentry(
            data=MappingProxyType(
                {
                    "entity_id": "camera.door",
                    "confidence": 95,
                    "ignore_zones": ["0,0,50,50"],
                }
            ),
            subentry_type="camera",
            title="Door",
            unique_id=None,
        ),
    )
    await hass.async_block_till_done()
    aioclient_mock.post(DETECTION, json=answer(prediction()))
    snapshot = CameraImage("image/jpeg", picture())
    with patch(
        "custom_components.clip_detect.services.camera.async_get_image",
        return_value=snapshot,
    ):
        camera = {"entity_id": "camera.door", "save": "never"}
        zone = await call(hass, "analyze_image", **camera)
        assert (zone["detected"], zone["confidence"]) == (False, 0)
        strict = await call(hass, "analyze_image", **camera, ignore_zones=[])
        assert (strict["detected"], strict["confidence"]) == (False, 90)
        loose = await call(
            hass, "analyze_image", **camera, ignore_zones=[], confidence=60
        )
        assert loose["detected"] is True


async def test_video_keeps_best_frame(hass, entry, media_folder, clip, aioclient_mock):
    """All frames are examined until one is good enough."""
    replies = [answer(prediction(confidence=s)) for s in (0.2, 0.6, 0.85, 0.99)]
    index = iter(replies)

    async def next_reply(*args):
        return AiohttpClientMockResponse("post", DETECTION, json=next(index))

    aioclient_mock.post(DETECTION, side_effect=next_reply)
    (media_folder / "clip.mp4").write_bytes(clip.read_bytes())
    result = await call(hass, "analyze_video", path=str(media_folder / "clip.mp4"))
    assert result["frames"] == 5
    assert (result["analyzed"], result["second"]) == (3, 2.0)
    assert result["confidence"] == 85
    assert Path(result["video"]).stat().st_size > 1000
    assert Path(result["image"]).stem == Path(result["video"]).stem


async def test_two_events_do_not_overwrite(hass, entry, media_folder, aioclient_mock):
    """Every analysis has its own files."""
    (media_folder / "a.jpg").write_bytes(picture())
    aioclient_mock.post(DETECTION, json=answer(prediction()))
    one = await call(hass, "analyze_image", path=str(media_folder / "a.jpg"))
    two = await call(hass, "analyze_image", path=str(media_folder / "a.jpg"))
    assert one["image"] != two["image"]
    assert Path(one["image"]).is_file()


async def test_errors(hass, entry, media_folder, aioclient_mock):
    """Problems are reported, without leaking addresses."""
    with pytest.raises(ClipDetectError) as error:
        await call(hass, "analyze_image", path="/etc/passwd")
    assert error.value.key == "path_not_allowed"
    with pytest.raises(ClipDetectError) as error:
        await call(hass, "analyze_image", path=str(media_folder / "none.jpg"))
    assert error.value.key == "file_not_found"
    (media_folder / "bad.jpg").write_bytes(b"hello")
    with pytest.raises(ClipDetectError) as error:
        await call(hass, "analyze_image", path=str(media_folder / "bad.jpg"))
    assert error.value.key == "invalid_image"
    aioclient_mock.get("http://nvr.test/a.jpg?token=abc", status=403)
    with pytest.raises(ClipDetectError) as error:
        await call(hass, "analyze_image", url="http://nvr.test/a.jpg?token=abc")
    assert "abc" not in str(error.value)
    assert "403" in str(error.value)
    with pytest.raises(vol.Invalid):
        await call(hass, "analyze_video", entity_id="camera.door")
    with pytest.raises(vol.Invalid):
        await call(hass, "analyze_image", path="/a", url="http://a.test/a.jpg")
    with pytest.raises(ClipDetectError) as error:
        await call(hass, "analyze_recording", entity_id="camera.other")
    assert error.value.key == "unsupported_camera"
    assert await hass.config_entries.async_unload(entry.entry_id)
    with pytest.raises(ClipDetectError) as error:
        await call(hass, "analyze_image", path="/a")
    assert error.value.key == "not_loaded"


async def test_hls(hass, aioclient_mock, tmp_path):
    """Header and segments are joined once, though tokens change."""
    base = "http://cam.test/live"
    first = '#EXTM3U\n#EXT-X-MAP:URI="init.mp4?t=1"\n#EXTINF:2.0,\ns1.m4s?t=1\n'
    second = first.replace("t=1", "t=2") + "#EXTINF:2.0,\ns2.m4s?t=2\n#EXT-X-ENDLIST"
    lists = iter([first, second])

    async def playlist(*args):
        return AiohttpClientMockResponse("get", f"{base}/list.m3u8", text=next(lists))

    aioclient_mock.get(f"{base}/list.m3u8", side_effect=playlist)
    aioclient_mock.get(f"{base}/init.mp4?t=1", content=b"I")
    aioclient_mock.get(f"{base}/s1.m4s?t=1", content=b"1")
    aioclient_mock.get(f"{base}/s2.m4s?t=2", content=b"2")
    await media.download_video(hass, f"{base}/list.m3u8", tmp_path / "x")
    assert (tmp_path / "x").read_bytes() == b"I12"


def test_clean_only_touches_our_files(tmp_path):
    """Old files are deleted, other people's files never."""
    old = time.time() - 10 * 86400
    ours = tmp_path / "door_20260101-101010-000001.jpg"
    recent = tmp_path / "door_20260109-101010-000001.mp4"
    other = tmp_path / "holiday.jpg"
    for file in (ours, recent, other):
        file.write_bytes(b"x")
    os.utime(ours, (old, old))
    os.utime(other, (old, old))
    assert storage.clean(tmp_path, 0) == 0
    assert storage.clean(tmp_path, 7) == 1
    assert sorted(f.name for f in tmp_path.iterdir()) == [recent.name, other.name]
