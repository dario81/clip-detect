"""Download, frame extraction and picture annotation."""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import AsyncGenerator, Mapping
from contextlib import aclosing
from ipaddress import IPv4Address, IPv6Address, ip_address
import logging
from pathlib import Path
import re
import shutil
import time
from typing import BinaryIO

import aiohttp
from PIL import Image, ImageDraw, ImageFont
from yarl import URL

from homeassistant.components import media_source
from homeassistant.components.ffmpeg import get_ffmpeg_manager
from homeassistant.components.media_player import async_process_play_media_url
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util.hass_dict import HassKey

from .const import MAX_PIXELS
from .detector import Detection
from .errors import ClipDetectError, RetryableError

_LOGGER = logging.getLogger(__name__)

MAX_IMAGE_SIZE = 30 * 1024 * 1024
MAX_VIDEO_SIZE = 500 * 1024 * 1024
MAX_PLAYLIST_SIZE = 1024 * 1024
MAX_SEGMENTS = 5000
MAX_REDIRECTS = 5
MAX_FRAMES = 600
FFMPEG_AT_ONCE = 2
HLS_MAX_TIME = 150  # s: some cameras deliver a clip in real time
HLS_MAX_TOTAL = 600  # s, however many segments the playlist lists
HLS_QUIET_END = 10  # s without new segments once the expected length arrived
HLS_QUIET_MAX = 30  # s without new segments in any case
GREEN = (0, 230, 64)

# Only real containers: ffmpeg also opens manifests, which name other files
CONTAINERS = "mov,mp4,matroska,webm,mpegts,mpeg,mpegvideo,avi,flv,asf,ogg,gif,mjpeg,h264,hevc,dhav"
INPUT_LIMITS = (
    *("-protocol_whitelist", "file", "-format_whitelist", CONTAINERS),
    *("-max_pixels", str(MAX_PIXELS)),
)
FFMPEG_SLOTS: HassKey[asyncio.Semaphore] = HassKey("clip_detect_ffmpeg")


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


def read_image(file: Path) -> bytes:
    """Return a local picture, refusing what is too large (blocking)."""
    if file.stat().st_size > MAX_IMAGE_SIZE:
        raise ClipDetectError("too_large")
    return file.read_bytes()


def copy_video(file: Path, target: Path) -> None:
    """Copy a local clip, refusing what is too large (blocking)."""
    if file.stat().st_size > MAX_VIDEO_SIZE:
        raise ClipDetectError("too_large")
    shutil.copyfile(file, target)


async def _addresses(hass: HomeAssistant, host: str) -> list[IPv4Address | IPv6Address]:
    """Return the numeric addresses of a host."""
    connector = async_get_clientsession(hass).connector
    try:
        found = await connector.async_resolve_host(host)
    except (OSError, aiohttp.ClientError) as err:
        raise RetryableError("download_failed", error=type(err).__name__) from err
    return [ip_address(item["host"].split("%", 1)[0]) for item in found]


class _Web:
    """Reads addresses, including those served by Home Assistant itself.

    Playlists and redirects come from outside: they may lead to the internet or
    back to where they came from, but not to other devices of the home network.
    With remote, not even the first address may lead there.
    """

    def __init__(
        self, hass: HomeAssistant, address: str, *, remote: bool = False
    ) -> None:
        self.hass = hass
        self._remote = remote
        self._session = async_get_clientsession(hass)
        self._local: URL | None = None
        if address.startswith("/") and not remote:
            scheme = "https" if hass.config.api and hass.config.api.use_ssl else "http"
            address = f"{scheme}://127.0.0.1:{hass.http.server_port}{address}"
            self._local = self._parse(address).origin()
        self.url = self._parse(address)

    @staticmethod
    def _parse(address: str) -> URL:
        try:
            url = URL(address, encoded=True)
            url.origin()
        except ValueError as err:
            raise ClipDetectError("invalid_address") from err
        if url.scheme not in ("http", "https"):
            raise ClipDetectError("invalid_address")
        return url

    def join(self, base: URL, address: str) -> URL:
        """Return the address of something named in a playlist or redirect."""
        try:
            return self._parse(str(base.join(URL(address, encoded=True))))
        except ValueError as err:
            raise ClipDetectError("invalid_address") from err

    async def _check(self, url: URL) -> None:
        """Refuse addresses of the home network chosen by someone else."""
        if not self._remote and url.origin() == self.url.origin():
            return
        found = await _addresses(self.hass, url.host)
        if found and all(ip.is_global and not ip.is_multicast for ip in found):
            return
        # Another port of the same device is fine, unless it is this one
        if (
            not self._remote
            and url.host == self.url.host
            and not any(ip.is_loopback or ip.is_unspecified for ip in found)
        ):
            return
        raise ClipDetectError("address_refused")

    async def chunks(self, url: URL, seconds: float = 60) -> AsyncGenerator[bytes]:
        """Give the content piece by piece."""
        try:
            for _ in range(MAX_REDIRECTS + 1):
                await self._check(url)
                async with self._session.get(
                    url,
                    timeout=aiohttp.ClientTimeout(total=seconds),
                    # The certificate of Home Assistant never matches the
                    # loopback address
                    ssl=url.origin() != self._local,
                    allow_redirects=False,
                ) as response:
                    if response.status in (301, 302, 303, 307, 308):
                        url = self.join(url, response.headers.get("Location", ""))
                        continue
                    if response.status != 200:
                        raise RetryableError("download_status", status=response.status)
                    async for chunk in response.content.iter_chunked(1 << 18):
                        yield chunk
                    return
            raise ClipDetectError("invalid_address")
        except (TimeoutError, aiohttp.ClientError) as err:
            # The address may hold credentials: keep it out of the message
            raise RetryableError("download_failed", error=type(err).__name__) from err

    async def read(self, url: URL, limit: int, seconds: float = 60) -> bytes:
        """Return the whole content, refusing what is too large."""
        content = bytearray()
        async with aclosing(self.chunks(url, seconds)) as chunks:
            async for chunk in chunks:
                content += chunk
                if len(content) > limit:
                    raise ClipDetectError("too_large")
        return bytes(content)


async def download_image(
    hass: HomeAssistant, address: str, *, remote: bool = False
) -> bytes:
    """Download a picture. Remote means that the user did not choose the address."""
    web = _Web(hass, address, remote=remote)
    return await web.read(web.url, MAX_IMAGE_SIZE, 30)


async def download_video(
    hass: HomeAssistant,
    address: str,
    target: Path,
    duration: float | None = None,
    *,
    remote: bool = False,
) -> None:
    """Download a video file or an HLS recording (MPEG-TS or fMP4)."""
    web = _Web(hass, address, remote=remote)
    with await hass.async_add_executor_job(target.open, "wb") as file:
        head = bytearray()
        playlist: bool | None = None
        size = 0
        async with aclosing(web.chunks(web.url, 180)) as chunks:
            async for chunk in chunks:
                size += len(chunk)
                if playlist is None:
                    head += chunk
                    if len(head) < 64:
                        continue
                    playlist = head.lstrip().startswith(b"#EXTM3U")
                    chunk = bytes(head)  # noqa: PLW2901
                elif playlist:
                    head += chunk
                if size > (MAX_PLAYLIST_SIZE if playlist else MAX_VIDEO_SIZE):
                    raise ClipDetectError("too_large")
                if not playlist:
                    await hass.async_add_executor_job(file.write, chunk)
        if playlist is None:  # a very short answer
            playlist = head.lstrip().startswith(b"#EXTM3U")
            if not playlist:
                file.write(head)
        if playlist:
            await _download_hls(web, head.decode(errors="replace"), file, duration)


async def _download_hls(
    web: _Web, playlist: str, file: BinaryIO, duration: float | None
) -> None:
    """Follow a playlist while it grows and join its segments.

    Some cameras never mark the end: the clip counts as complete when nothing
    new arrives for a while.
    """
    hass = web.hass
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
        base = web.join(base, variant)
        playlist = (await web.read(base, MAX_PLAYLIST_SIZE)).decode(errors="replace")

    taken: set[str] = set()
    size = 0
    segments = 0
    started = last = time.monotonic()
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
        expired = False
        for uri, header in uris:
            # Tokens may change at every reading. The name alone tells segments
            # apart, unless they differ only by their query.
            key = uri.split("?", 1)[0]
            if names[key] > 1:
                key = uri
            if key in taken:
                continue
            if len(taken) >= MAX_SEGMENTS:
                raise ClipDetectError("too_large")
            if time.monotonic() - started > HLS_MAX_TOTAL:
                expired = True
                break
            async with aclosing(web.chunks(web.join(base, uri))) as chunks:
                async for chunk in chunks:
                    size += len(chunk)
                    if size > MAX_VIDEO_SIZE:
                        raise ClipDetectError("too_large")
                    await hass.async_add_executor_job(file.write, chunk)
            taken.add(key)
            segments += not header
            last = time.monotonic()
        if "#EXT-X-ENDLIST" in playlist and not expired:
            break
        received = sum(float(n) for n in re.findall(r"#EXTINF:([0-9.]+)", playlist))
        quiet = time.monotonic() - last
        if segments and (
            quiet > HLS_QUIET_MAX
            or (duration and received >= duration - 1 and quiet > HLS_QUIET_END)
        ):
            _LOGGER.debug("Playlist without an end: %.0f s received", received)
            break
        if expired or time.monotonic() - started > HLS_MAX_TIME:
            _LOGGER.warning("Incomplete clip: using the %s segments received", segments)
            break
        await asyncio.sleep(1)
        playlist = (await web.read(base, MAX_PLAYLIST_SIZE)).decode(errors="replace")
    if not segments:
        raise RetryableError("empty_video")


async def _ffmpeg(hass: HomeAssistant, *arguments: str) -> tuple[bool, str]:
    """Run ffmpeg and return whether it succeeded and what it complained about."""
    slots = hass.data.setdefault(FFMPEG_SLOTS, asyncio.Semaphore(FFMPEG_AT_ONCE))
    async with slots:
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
        except BaseException as err:
            if process.returncode is None:
                process.kill()
                await process.wait()
            if isinstance(err, TimeoutError):
                return False, "time expired"
            raise
    return process.returncode == 0, complaint.decode(errors="replace")[-300:]


async def extract_frames(
    hass: HomeAssistant, video: Path, folder: Path, rate: float, width: int
) -> list[Path]:
    """Save frames as JPEG, never larger than the video."""
    _, complaint = await _ffmpeg(
        hass,
        *(*INPUT_LIMITS, "-i", str(video)),
        *(
            "-vf",
            f"fps={rate},scale=w=min({width}\\,iw):h=min({width * 2}\\,ih)"
            ":force_original_aspect_ratio=decrease:force_divisible_by=2",
        ),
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


async def make_playable(hass: HomeAssistant, video: Path, folder: Path) -> Path | None:
    """Repackage as MP4 without re-encoding the video.

    Apple devices need the hvc1 tag. The sound is converted only when MP4 cannot
    hold it. What cannot be repackaged is not a clip, and is never given back.
    """
    output = folder / "playable.mp4"
    common = (*INPUT_LIMITS, "-i", str(video), "-map", "0:v:0", "-map", "0:a?")
    complaint = ""
    for sound in ("copy", "aac"):
        for tag in (("-tag:v", "hvc1"), ()):
            done, complaint = await _ffmpeg(
                hass,
                *(*common, "-c:v", "copy", "-c:a", sound, *tag),
                *("-movflags", "+faststart", str(output)),
            )
            if done:
                return output
    _LOGGER.warning("The clip cannot be saved as MP4")
    _LOGGER.debug("ffmpeg: %s", complaint)
    return None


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
