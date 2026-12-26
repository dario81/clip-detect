"""Tests of the camera integrations."""

import base64
from datetime import datetime
import hashlib
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.clip_detect.errors import ClipDetectError
from custom_components.clip_detect.sources import arlo, imou
from custom_components.clip_detect.sources.imou_picture import (
    OFB,
    UnreadablePicture,
    open_picture,
)
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .conftest import DETECTION, answer, picture, prediction
from .test_actions import call

SERIAL = "ABC123"


def md5(text):
    """Return the digest as text."""
    return hashlib.md5(text.encode()).hexdigest()


def packet(extension, body):
    """Wrap a body as the cameras do."""
    head = b"DHAV" + bytes(18) + bytes([len(extension)]) + bytes(1)
    return head + extension + body + b"dhav" + bytes(4)


def ecb_packet(jpeg):
    """Encrypt the first part with the serial number."""
    size = 1024
    key = base64.b64encode(md5(f"HS:{md5(SERIAL)}")[:12].encode())
    hidden = Cipher(algorithms.AES(key), modes.ECB()).encryptor().update(jpeg[:size])
    field = bytes([0x95, 0]) + (0).to_bytes(2, "little") + size.to_bytes(4, "little")
    return packet(field, hidden + jpeg[size:])


def ofb_packet(jpeg, secret):
    """Encrypt the first part with a password."""
    size, vector = 1000, bytes(range(16))
    base = md5(f"admin:Login to {SERIAL}:{secret}").upper()
    key = hashlib.pbkdf2_hmac("sha256", base.encode(), SERIAL.encode(), 20000, 32)
    hidden = Cipher(algorithms.AES(key), OFB(vector)).encryptor().update(jpeg[:size])
    field = bytes([0xB5, 43, 0]) + bytes(3) + size.to_bytes(3, "little")
    return packet(field + bytes(18) + vector, hidden + jpeg[size:])


def test_open_picture():
    """Both kinds of encryption are opened, wrong keys are recognized."""
    jpeg = picture()
    assert open_picture(jpeg, SERIAL) == jpeg
    assert open_picture(packet(b"", jpeg), SERIAL) == jpeg
    assert open_picture(ecb_packet(jpeg), SERIAL) == jpeg
    assert open_picture(ofb_packet(jpeg, "pass"), SERIAL, "pass") == jpeg
    assert open_picture(ofb_packet(jpeg, SERIAL), SERIAL, "pass") == jpeg
    with pytest.raises(UnreadablePicture):
        open_picture(ofb_packet(jpeg, "other"), SERIAL, "pass")
    with pytest.raises(UnreadablePicture):
        open_picture(b"garbage", SERIAL)


def imou_camera(hass):
    """Register an Imou camera."""
    owner = MockConfigEntry(domain="imou_life")
    owner.add_to_hass(hass)
    owner.runtime_data = SimpleNamespace(picture_passwords={SERIAL: "pass"})
    return er.async_get(hass).async_get_or_create(
        "camera",
        "imou_life",
        f"{SERIAL}_0$camera",
        suggested_object_id="yard",
        config_entry=owner,
    )


async def test_imou_alert(hass, entry, aioclient_mock):
    """The picture of the alert is fetched again until ready, then analyzed."""
    camera = imou_camera(hass)
    push = ModuleType("pyimouapi2.push")
    push.alarm_picture_url = lambda raw: raw.get("picture")
    modules = {"pyimouapi2": ModuleType("pyimouapi2"), "pyimouapi2.push": push}
    aioclient_mock.get("http://imou.test/p", content=ofb_packet(picture(), "pass"))
    aioclient_mock.post(DETECTION, json=answer(prediction()))
    with patch.dict(sys.modules, modules):
        hass.bus.async_fire(
            "imou_life_alarm",
            {"device_id": SERIAL, "raw": {"picture": "http://imou.test/p"}},
        )
        result = await call(hass, "analyze_imou_alert", entity_id=camera.entity_id)
    assert result["detected"] is True


def test_picture_with_a_short_header():
    """A packet cut in the middle of its header is refused, not a crash."""
    for extension in (bytes([0xB5, 0, 0, 0]), bytes([0xB5, 43]) + bytes(30)):
        with pytest.raises(UnreadablePicture):
            open_picture(packet(extension, picture()), SERIAL, "pass")


@pytest.mark.parametrize(
    ("address", "key"),
    [
        ("/api/states", "invalid_address"),
        ("x", "invalid_address"),
        ("http://[", "invalid_address"),
        ("file:///etc/passwd", "invalid_address"),
        ("http://127.0.0.1:8123/a.jpg", "address_refused"),
        ("http://router.home/a.jpg", "address_refused"),
    ],
)
async def test_imou_alert_addresses(hass, entry, aioclient_mock, address, key):
    """An alert cannot send Home Assistant to the home network."""
    camera = imou_camera(hass)
    push = ModuleType("pyimouapi2.push")
    push.alarm_picture_url = lambda raw: raw.get("picture")
    modules = {"pyimouapi2": ModuleType("pyimouapi2"), "pyimouapi2.push": push}
    with patch.dict(sys.modules, modules):
        hass.bus.async_fire(
            "imou_life_alarm", {"device_id": SERIAL, "raw": {"picture": address}}
        )
        with pytest.raises(ClipDetectError) as err:
            await call(hass, "analyze_imou_alert", entity_id=camera.entity_id)
    assert err.value.key == key
    assert aioclient_mock.call_count == 0


async def test_imou_alerts_do_not_pile_up(hass):
    """Old alerts are forgotten and endless addresses ignored."""
    alerts = imou.ImouAlerts(hass)
    push = ModuleType("pyimouapi2.push")
    push.alarm_picture_url = lambda raw: raw.get("picture")
    modules = {"pyimouapi2": ModuleType("pyimouapi2"), "pyimouapi2.push": push}

    def event(serial, address):
        return SimpleNamespace(data={"device_id": serial, "raw": {"picture": address}})

    with patch.dict(sys.modules, modules), patch.object(imou, "ALERT_AGE", 0):
        for number in range(20):
            await alerts.receive(event(f"S{number}", "https://imou.test/p"))
        await alerts.receive(event("long", "https://imou.test/" + "a" * 5000))
    assert list(alerts._last) == ["S19"]


async def test_imou_without_alert(hass, entry):
    """Without an alert the action gives up."""
    camera = imou_camera(hass)
    with patch.object(imou, "ALERT_WAIT", 0.05), pytest.raises(ClipDetectError) as err:
        await call(hass, "analyze_imou_alert", entity_id=camera.entity_id)
    assert err.value.key == "no_alert"


async def test_imou_recording(hass):
    """The recording closest to the movement is chosen."""
    camera = imou_camera(hass)

    def child(start, end):
        name = (
            f"media-source://imou_life/play|a|b|c|d|2026-01-05 {start}|2026-01-05 {end}"
        )
        return SimpleNamespace(media_content_id=name)

    day = SimpleNamespace(
        children=[
            SimpleNamespace(media_content_id="media-source://imou_life/other"),
            child("10:00:00", "10:00:20"),
            child("10:04:58", "10:05:20"),
            child("10:05:25", "10:05:40"),
        ]
    )
    since = datetime(2026, 1, 5, 10, 5, tzinfo=dt_util.get_default_time_zone())
    with patch.object(imou.media_source, "async_browse_media", return_value=day):
        clip = await imou.find_clip(hass, camera, since, 0)
        assert clip.start.strftime("%H:%M:%S") == "10:04:58"
        with pytest.raises(ClipDetectError) as err:
            await imou.find_clip(hass, camera, since.replace(hour=12), 0)
    assert err.value.key == "no_recording"


async def test_arlo_recording(hass, entry, clip, aioclient_mock):
    """The address of the last recording comes from the camera."""
    camera = er.async_get(hass).async_get_or_create(
        "camera", "aarlo", "x", suggested_object_id="porch"
    )
    address = "https://arlo.test/1767603900000.mp4?sig=1"
    hass.states.async_set(camera.entity_id, "idle", {"last_video": address})
    aioclient_mock.get(address, content=clip.read_bytes())
    aioclient_mock.post(DETECTION, json=answer(prediction()))
    result = await call(hass, "analyze_recording", entity_id=camera.entity_id)
    assert result["detected"] is True
    assert result["clip_start"] == arlo.clip_start(address).isoformat()


@pytest.mark.parametrize(
    ("address", "key"),
    [
        ("/api/states", "invalid_address"),
        ("http://router.home/a.mp4", "address_refused"),
    ],
)
async def test_arlo_addresses(hass, entry, aioclient_mock, address, key):
    """The address of a recording cannot lead to the home network."""
    camera = er.async_get(hass).async_get_or_create(
        "camera", "aarlo", "x", suggested_object_id="porch"
    )
    hass.states.async_set(camera.entity_id, "idle", {"last_video": address})
    with pytest.raises(ClipDetectError) as err:
        await call(hass, "analyze_recording", entity_id=camera.entity_id)
    assert err.value.key == key
    assert aioclient_mock.call_count == 0
