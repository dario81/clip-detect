"""Download, frame extraction and picture annotation."""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Mapping
import logging
from pathlib import Path
import re
import time

import aiohttp
from PIL import Image, ImageDraw, ImageFont
from yarl import URL

from homeassistant.components import media_source
from homeassistant.components.ffmpeg import get_ffmpeg_manager
from homeassistant.components.media_player import async_process_play_media_url
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .detector import Detection
from .errors import ClipDetectError, RetryableError

_LOGGER = logging.getLogger(__name__)

MAX_IMAGE_SIZE = 30 * 1024 * 1024
MAX_VIDEO_SIZE = 500 * 1024 * 1024
MAX_FRAMES = 600
HLS_MAX_TIME = 150  # s: some cameras deliver a clip in real time
HLS_QUIET_END = 10  # s without new segments once the expected length arrived
HLS_QUIET_MAX = 30  # s without new segments in any case
GREEN = (0, 230, 64)


async def resolve(hass: HomeAssistant, media_content_id: str) -> str | Path:
    """Turn a media source identifier into an address or a local file."""
    try:
        media = await media_source.async_resolve_media(hass, media_content_id, None)
    except HomeAssistantError as err:
        raise RetryableError("media_unavailable", error=err) from err
    if path := getattr(media, "path", None):
        return Path(path)
    return async_process_play_media_url(hass, media.url, allow_relative_url=True)


def allowed_path(hass: HomeAssistant, path: str | Path) -> Path:
    """Return the path if Home Assistant is allowed to read it (blocking)."""
    file = Path(path)
    if not hass.config.is_allowed_path(str(file)):
        raise ClipDetectError("path_not_allowed", path=file)
    if not file.is_file():
        raise ClipDetectError("file_not_found", path=file)
    return file


class _Web:
    """Reads addresses, including those served by Home Assistant itself."""

    def __init__(self, hass: HomeAssistant, address: str) -> None:
        self._session = async_get_clientsession(hass)
        self._local: URL | None = None
        if address.startswith("/"):
            scheme = "https" if hass.config.api and hass.config.api.use_ssl else "http"
            address = f"{scheme}://127.0.0.1:{hass.http.server_port}{address}"
            self._local = URL(address, encoded=True).origin()
        self.url = URL(address, encoded=True)

    async def read(self, url: URL, limit: int, seconds: float = 60) -> bytes:
        """Return the whole content, refusing what is too large."""
        # The certificate of Home Assistant never matches the loopback address
        ssl = url.origin() != self._local
        try:
            async with self._session.get(
                url, timeout=aiohttp.ClientTimeout(total=seconds), ssl=ssl
            ) as response:
                if response.status != 200:
                    raise RetryableError("download_status", status=response.status)
                content = bytearray()
                async for chunk in response.content.iter_chunked(1 << 16):
                    content += chunk
                    if len(content) > limit:
                        raise ClipDetectError("too_large")
        except (TimeoutError, aiohttp.ClientError) as err:
            # The address may hold credentials: keep it out of the message
            raise RetryableError("download_failed", error=type(err).__name__) from err
        return bytes(content)


async def download_image(hass: HomeAssistant, address: str) -> bytes:
    """Download a picture."""
    web = _Web(hass, address)
    return await web.read(web.url, MAX_IMAGE_SIZE, 30)


async def download_video(
    hass: HomeAssistant, address: str, target: Path, duration: float | None = None
) -> None:
    """Download a video file or an HLS recording (MPEG-TS or fMP4)."""
    web = _Web(hass, address)
    content = await web.read(web.url, MAX_VIDEO_SIZE, 180)
    if content.lstrip()[:7] == b"#EXTM3U":
        content = await _download_hls(web, content.decode(errors="replace"), duration)
    await hass.async_add_executor_job(target.write_bytes, content)


async def _download_hls(web: _Web, playlist: str, duration: float | None) -> bytes:
    """Follow a playlist while it grows and join its segments.

    Some cameras never mark the end: the clip counts as complete when nothing
    new arrives for a while.
    """
    base = web.url
    if "#EXT-X-STREAM-INF" in playlist:
        variant = next(
            (
                row
                for row in map(str.strip, playlist.splitlines())
                if row[:1] not in "#"
            ),
            None,
        )
        if not variant:
            raise ClipDetectError("empty_video")
        base = base.join(URL(variant, encoded=True))
        playlist = (await web.read(base, MAX_IMAGE_SIZE)).decode(errors="replace")

    taken: set[str] = set()
    content = bytearray()
    segments = 0
    last = time.monotonic()
    deadline = last + HLS_MAX_TIME
    while True:
        if re.search(r"#EXT-X-KEY:(?!METHOD=NONE)", playlist) or (
            "#EXT-X-BYTERANGE" in playlist
        ):
            raise ClipDetectError("unsupported_playlist")
        uris = []
        for row in map(str.strip, playlist.splitlines()):
            header = re.search(r'^#EXT-X-MAP:.*URI="([^"]+)"', row)
            uri = header.group(1) if header else row
            if uri and (header or not uri.startswith("#")):
                uris.append((uri, header is not None))
        names = Counter(uri.split("?", 1)[0] for uri, _ in uris)
        for uri, header in uris:
            # Tokens may change at every reading. The name alone tells segments
            # apart, unless they differ only by their query.
            key = uri.split("?", 1)[0]
            if names[key] > 1:
                key = uri
            if key in taken:
                continue
            content += await web.read(base.join(URL(uri, encoded=True)), MAX_VIDEO_SIZE)
            if len(content) > MAX_VIDEO_SIZE:
                raise ClipDetectError("too_large")
            taken.add(key)
            segments += not header
            last = time.monotonic()
        if "#EXT-X-ENDLIST" in playlist:
            break
        received = sum(float(n) for n in re.findall(r"#EXTINF:([0-9.]+)", playlist))
        quiet = time.monotonic() - last
        if segments and (
            quiet > HLS_QUIET_MAX
            or (duration and received >= duration - 1 and quiet > HLS_QUIET_END)
        ):
            _LOGGER.debug("Playlist without an end: %.0f s received", received)
            break
        if time.monotonic() > deadline:
            _LOGGER.warning("Incomplete clip: using the %s segments received", segments)
            break
        await asyncio.sleep(1)
        playlist = (await web.read(base, MAX_IMAGE_SIZE)).decode(errors="replace")
    if not segments:
        raise RetryableError("empty_video")
    return bytes(content)


async def _ffmpeg(hass: HomeAssistant, *arguments: str) -> tuple[bool, str]:
    """Run ffmpeg and return whether it succeeded and what it complained about."""
    process = await asyncio.create_subprocess_exec(
        get_ffmpeg_manager(hass).binary,
        *("-nostdin", "-y", "-loglevel", "error"),
        *arguments,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(180):
            _, complaint = await process.communicate()
    except BaseException:
        if process.returncode is None:
            process.kill()
            await process.wait()
        raise
    return process.returncode == 0, complaint.decode(errors="replace")[-300:]


async def extract_frames(
    hass: HomeAssistant, video: Path, folder: Path, rate: float, width: int
) -> list[Path]:
    """Save frames as JPEG, never larger than the video."""
    _, complaint = await _ffmpeg(
        hass,
        *("-i", str(video)),
        *("-vf", f"fps={rate},scale=w=min({width}\\,iw):h=-2"),
        *("-frames:v", str(MAX_FRAMES), "-q:v", "3"),
        str(folder / "frame_%04d.jpg"),
    )
    frames = await hass.async_add_executor_job(
        lambda: sorted(folder.glob("frame_*.jpg"))
    )
    if not frames:
        _LOGGER.debug("ffmpeg: %s", complaint)
        raise ClipDetectError("no_frames")
    return frames


async def make_playable(hass: HomeAssistant, video: Path, folder: Path) -> Path:
    """Repackage as MP4 without re-encoding. Apple devices need the hvc1 tag."""
    output = folder / "playable.mp4"
    common = ("-i", str(video), "-map", "0:v:0", "-map", "0:a?", "-c", "copy")
    for tag in (("-tag:v", "hvc1"), ()):
        done, _ = await _ffmpeg(
            hass, *common, *tag, "-movflags", "+faststart", str(output)
        )
        if done:
            return output
    return video


def annotate(picture: Path, found: list[Detection], names: Mapping[str, str]) -> None:
    """Draw a labelled box around every object (blocking)."""
    with Image.open(picture) as original:
        image = original.convert("RGB")
    draw = ImageDraw.Draw(image)
    unit = max(image.width, 640) / 1280
    font = ImageFont.load_default(size=round(26 * unit))
    height = round(34 * unit)
    for item in found:
        x1, y1 = max(0, item.box[0]), max(0, item.box[1])
        x2 = max(x1, min(image.width - 1, item.box[2]))
        y2 = max(y1, min(image.height - 1, item.box[3]))
        draw.rectangle((x1, y1, x2, y2), outline=GREEN, width=max(2, round(4 * unit)))
        text = f"{names.get(item.label, item.label)} {round(item.score * 100)}%"
        length = draw.textlength(text, font=font) + 12 * unit
        # Above the box, or inside it when there is no room
        top = y1 - height if y1 >= height else y1
        left = max(0, min(x1, image.width - length))
        draw.rectangle((left, top, left + length, top + height), fill=GREEN)
        draw.text((left + 6 * unit, top + unit), text, fill=(0, 0, 0), font=font)
    image.save(picture, "JPEG", quality=90)
