"""Tests of the limits on what comes from outside."""

from pathlib import Path
import subprocess
from unittest.mock import patch

import imageio_ffmpeg
import pytest
import voluptuous as vol

from custom_components.clip_detect import analysis, detector, media
from custom_components.clip_detect.errors import ClipDetectError, RetryableError
from homeassistant.setup import async_setup_component

from .conftest import DETECTION, answer, picture, prediction
from .test_actions import call

LIST = "https://cloud.test/list.m3u8"
SEGMENT = "#EXTM3U\n#EXTINF:2.0,\n{}\n#EXT-X-ENDLIST\n"


async def refused(hass, target, address=LIST):
    """Return why a download was refused."""
    with pytest.raises(ClipDetectError) as err:
        await media.download_video(hass, address, target)
    return err.value.key


@pytest.mark.parametrize(
    "address",
    [
        "http://127.0.0.1:8123/api/",
        "http://[::1]/",
        "http://[::ffff:192.168.1.1]/",
        "http://0.0.0.0/",
        "http://169.254.169.254/latest",
        "http://router.home/status",
        "//router.home/status",
    ],
)
async def test_playlist_cannot_reach_home(hass, aioclient_mock, tmp_path, address):
    """Segments, headers, variants and redirects to local devices are refused."""
    target = tmp_path / "x"
    for text in (
        SEGMENT.format(address),
        f'#EXTM3U\n#EXT-X-MAP:URI="{address}"\n#EXTINF:2.0,\na.ts\n#EXT-X-ENDLIST',
        f"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\n{address}\n",
    ):
        aioclient_mock.clear_requests()
        aioclient_mock.get(LIST, text=text)
        assert await refused(hass, target) == "address_refused"
        assert aioclient_mock.call_count == 1
    aioclient_mock.clear_requests()
    aioclient_mock.get(LIST, status=302, headers={"Location": address})
    assert await refused(hass, target) == "address_refused"
    assert aioclient_mock.call_count == 1


async def test_addresses_that_still_work(hass, aioclient_mock, tmp_path):
    """The internet, and the device that the user chose, can be reached."""
    target = tmp_path / "x"
    aioclient_mock.get(LIST, text=SEGMENT.format("https://cdn.test/1.ts"))
    aioclient_mock.get(
        "https://cdn.test/1.ts", status=302, headers={"Location": "/2.ts"}
    )
    aioclient_mock.get("https://cdn.test/2.ts", content=b"cloud")
    await media.download_video(hass, LIST, target)
    assert target.read_bytes() == b"cloud"
    aioclient_mock.get(
        "http://nvr.home/a", text=SEGMENT.format("http://nvr.home:1984/1.ts")
    )
    aioclient_mock.get("http://nvr.home:1984/1.ts", content=b"local")
    await media.download_video(hass, "http://nvr.home/a", target)
    assert target.read_bytes() == b"local"


async def test_endless_redirects(hass, aioclient_mock, tmp_path):
    """Redirects are followed a few times only."""
    aioclient_mock.get(LIST, status=302, headers={"Location": LIST})
    assert await refused(hass, tmp_path / "x") == "invalid_address"
    assert aioclient_mock.call_count == media.MAX_REDIRECTS + 1


async def test_download_sizes(hass, aioclient_mock, tmp_path):
    """Playlists, segments and files each have a limit."""
    target = tmp_path / "x"
    aioclient_mock.get(LIST, text="#EXTM3U\n" + "a\n" * media.MAX_PLAYLIST_SIZE)
    assert await refused(hass, target) == "too_large"
    aioclient_mock.clear_requests()
    aioclient_mock.get(LIST, text="#EXTM3U\n1.ts\n2.ts\n#EXT-X-ENDLIST")
    aioclient_mock.get("https://cloud.test/1.ts", content=b"x" * 60)
    aioclient_mock.get("https://cloud.test/2.ts", content=b"x" * 60)
    with patch.object(media, "MAX_VIDEO_SIZE", 100):
        assert await refused(hass, target) == "too_large"
    with patch.object(media, "MAX_SEGMENTS", 1):
        assert await refused(hass, target) == "too_large"
    aioclient_mock.get("https://cloud.test/big.mp4", content=b"x" * 200)
    with patch.object(media, "MAX_VIDEO_SIZE", 100):
        assert await refused(hass, target, "https://cloud.test/big.mp4") == "too_large"


async def test_short_answers(hass, aioclient_mock, tmp_path):
    """Very short answers are handled like the others."""
    target = tmp_path / "x"
    aioclient_mock.get("https://cloud.test/a", content=b"tiny")
    await media.download_video(hass, "https://cloud.test/a", target)
    assert target.read_bytes() == b"tiny"
    aioclient_mock.get(LIST, text="#EXTM3U\n1\n#EXT-X-ENDLIST")
    aioclient_mock.get("https://cloud.test/1", content=b"one")
    await media.download_video(hass, LIST, target)
    assert target.read_bytes() == b"one"


async def test_slow_playlist_ends(hass, aioclient_mock, tmp_path):
    """The time limit counts between segments too."""
    aioclient_mock.get(LIST, text="#EXTM3U\n1.ts\n2.ts\n#EXT-X-ENDLIST")
    with patch.object(media, "HLS_MAX_TOTAL", -1), pytest.raises(RetryableError) as err:
        await media.download_video(hass, LIST, tmp_path / "x")
    assert err.value.key == "empty_video"
    assert aioclient_mock.call_count == 1


async def test_local_file_sizes(hass, entry, media_folder):
    """Large local files are not read."""
    file = media_folder / "large.jpg"
    with file.open("wb") as handle:
        handle.truncate(media.MAX_IMAGE_SIZE + 1)
    with pytest.raises(ClipDetectError) as err:
        await call(hass, "analyze_image", path=str(file))
    assert err.value.key == "too_large"
    with file.open("wb") as handle:
        handle.truncate(media.MAX_VIDEO_SIZE + 1)
    with pytest.raises(ClipDetectError) as err:
        await call(hass, "analyze_video", path=str(file))
    assert err.value.key == "too_large"


async def test_pictures(hass, entry, media_folder):
    """Huge pictures and unusual formats are not decoded."""
    file = media_folder / "a.png"
    file.write_bytes(picture((9000, 9000), "PNG"))
    with pytest.raises(ClipDetectError) as err:
        await call(hass, "analyze_image", path=str(file))
    assert err.value.key == "too_large"
    file.write_bytes(picture(kind="EPS"))
    with pytest.raises(ClipDetectError) as err:
        await call(hass, "analyze_image", path=str(file))
    assert err.value.key == "invalid_image"


@pytest.mark.parametrize(
    "reply",
    [
        {"text": '{"success":true,"predictions":[]}' + " " * detector.MAX_ANSWER_SIZE},
        {
            "text": '{"predictions":[{"label":"person","confidence":NaN,'
            '"x_min":0,"y_min":0,"x_max":1,"y_max":1}]}'
        },
        {
            "text": '{"predictions":[{"label":"person","confidence":0.9,'
            '"x_min":Infinity,"y_min":0,"x_max":1,"y_max":1}]}'
        },
        {"status": 302, "headers": {"Location": "http://router.home/"}},
    ],
)
async def test_bad_server_answers(hass, entry, media_folder, aioclient_mock, reply):
    """Huge, meaningless and redirected answers are errors of ours."""
    (media_folder / "a.jpg").write_bytes(picture())
    aioclient_mock.post(DETECTION, **reply)
    with pytest.raises(ClipDetectError) as err:
        await call(hass, "analyze_image", path=str(media_folder / "a.jpg"))
    assert err.value.key in ("server_answer", "server_status")
    assert aioclient_mock.call_count == 1


async def test_many_zones(hass, entry, media_folder, clip, aioclient_mock):
    """The zones are limited, and read once for each clip."""
    file = media_folder / "clip.mp4"
    file.write_bytes(clip.read_bytes())
    with pytest.raises(vol.Invalid):
        await call(hass, "analyze_video", path=str(file), ignore_zones=["0,0,1,1"] * 51)
    aioclient_mock.post(DETECTION, json=answer(prediction(confidence=0.4)))
    with patch.object(analysis, "parse_zone", wraps=analysis.parse_zone) as parse:
        await call(hass, "analyze_video", path=str(file), ignore_zones=["0,0,1,1"])
    assert parse.call_count == 1


@pytest.fixture
async def ffmpeg(hass):
    """Load the component that runs ffmpeg."""
    assert await async_setup_component(hass, "ffmpeg", {})


def make(target: Path, *arguments: str) -> None:
    """Create a clip."""
    subprocess.run(
        [
            *(imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error"),
            *("-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=5"),
            *(*arguments, str(target)),
        ],
        check=True,
    )


async def test_manifest_is_not_a_clip(hass, ffmpeg, clip, tmp_path):
    """A manifest cannot make ffmpeg open other files."""
    manifest = tmp_path / "clip"
    manifest.write_text(
        '<?xml version="1.0"?><MPD xmlns="urn:mpeg:dash:schema:mpd:2011" '
        'profiles="urn:mpeg:dash:profile:isoff-on-demand:2011" type="static" '
        'mediaPresentationDuration="PT2S" minBufferTime="PT1S"><Period>'
        '<AdaptationSet mimeType="video/mp4"><Representation id="0" bandwidth="1">'
        f"<BaseURL>file://{clip}</BaseURL></Representation></AdaptationSet>"
        "</Period></MPD>"
    )
    with pytest.raises(ClipDetectError) as err:
        await media.extract_frames(hass, manifest, tmp_path, 1, 1280)
    assert err.value.key == "no_frames"


async def test_other_data_is_never_saved(hass, ffmpeg, tmp_path):
    """What cannot become an MP4 is not given back as it is."""
    video = tmp_path / "clip"
    make(video, "-c:v", "huffyuv", "-f", "matroska")
    with video.open("ab") as file:
        file.write(b"SECRET")
    assert await media.extract_frames(hass, video, tmp_path, 1, 1280)
    assert await media.make_playable(hass, video, tmp_path) is None


@pytest.mark.parametrize("container", ["mpegts", "matroska", "avi", "mp4"])
async def test_common_clips(hass, ffmpeg, tmp_path, container):
    """Usual containers keep working, whatever their sound."""
    video = tmp_path / "clip"
    sound = "pcm_alaw" if container in ("matroska", "avi") else "aac"
    make(
        video,
        *("-f", "lavfi", "-i", "sine=duration=2:sample_rate=8000", "-ac", "1"),
        *("-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", sound, "-f", container),
    )
    frames = await media.extract_frames(hass, video, tmp_path, 1, 200)
    assert len(frames) == 2
    playable = await media.make_playable(hass, video, tmp_path)
    assert playable.read_bytes()[4:8] == b"ftyp"


async def test_large_frames(hass, ffmpeg, tmp_path):
    """Clips with enormous frames are refused, tall ones made smaller."""
    video = tmp_path / "clip"
    make(video, "-vf", "scale=100:1000", "-c:v", "mjpeg", "-f", "avi")
    (frame, *_) = await media.extract_frames(hass, video, tmp_path, 1, 200)
    from PIL import Image

    with Image.open(frame) as image:
        assert image.size == (40, 400)
    for old in tmp_path.glob("frame_*"):
        old.unlink()
    with (
        patch.object(media, "INPUT_LIMITS", (*media.INPUT_LIMITS[:-1], str(50 * 1000))),
        pytest.raises(ClipDetectError),
    ):
        await media.extract_frames(hass, video, tmp_path, 1, 200)
