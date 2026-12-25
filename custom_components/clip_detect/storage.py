"""Saved pictures and clips."""

from __future__ import annotations

from datetime import datetime
import logging
from pathlib import Path
import re
import shutil
import time

from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

# Only files named like this are ever deleted
_OURS = re.compile(r".+_\d{8}-\d{6}-\d{6}\.(jpg|mp4)")


def folder_path(hass: HomeAssistant, folder: str) -> Path:
    """Return the output folder, inside the media folder of Home Assistant."""
    media = hass.config.media_dirs
    root = media.get("local") or next(iter(media.values()), hass.config.path("media"))
    return Path(root) / folder


def save(
    folder: Path, name: str, moment: datetime, image: Path, video: Path | None
) -> tuple[str, str | None]:
    """Copy the files under a name that is never reused (blocking)."""
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{name}_{moment:%Y%m%d-%H%M%S-%f}"
    saved_image = folder / f"{stem}.jpg"
    shutil.copyfile(image, saved_image)
    if video is None:
        return str(saved_image), None
    saved_video = folder / f"{stem}.mp4"
    shutil.copyfile(video, saved_video)
    return str(saved_image), str(saved_video)


def clean(folder: Path, days: float) -> int:
    """Delete our files older than the given days; 0 keeps them (blocking)."""
    if not days or not folder.is_dir():
        return 0
    limit = time.time() - days * 86400
    removed = 0
    for file in folder.iterdir():
        if not _OURS.fullmatch(file.name):
            continue
        try:
            if file.is_file() and file.stat().st_mtime < limit:
                file.unlink()
                removed += 1
        except OSError as err:
            _LOGGER.warning("Cannot delete %s: %s", file.name, err)
    return removed
