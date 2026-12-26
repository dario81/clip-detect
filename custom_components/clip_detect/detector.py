"""Client for servers that speak the DeepStack object detection API.

Blue Onyx, CodeProject.AI Server and DeepStack all offer it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
import io
import json
import math

import aiohttp
from PIL import Image

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import MAX_PIXELS
from .errors import ClipDetectError
from .zones import Zone

DETECTION_PATH = "/v1/vision/detection"
# Ask for weaker detections too: the best score is reported even when it is
# below the threshold, which helps when choosing one.
SCORE_FLOOR = 0.3
FORMATS = ("JPEG", "PNG", "WEBP", "GIF", "BMP")
MAX_ANSWER_SIZE = 1024 * 1024
MAX_DETECTIONS = 100


@dataclass(frozen=True, slots=True)
class Detection:
    """An object found in a picture. Score is 0-1, the box is in pixels."""

    label: str
    score: float
    box: tuple[int, int, int, int]

    def as_dict(self) -> dict:
        """Return the form used in action responses."""
        return {
            "label": self.label,
            "confidence": round(self.score * 100),
            "box": list(self.box),
        }


def _as_jpeg(content: bytes) -> tuple[bytes, int, int]:
    """Return the picture as JPEG, with its width and height."""
    try:
        with Image.open(io.BytesIO(content), formats=FORMATS) as picture:
            if picture.width * picture.height > MAX_PIXELS:
                raise ClipDetectError("too_large")
            if picture.format == "JPEG":
                return content, picture.width, picture.height
            output = io.BytesIO()
            picture.convert("RGB").save(output, "JPEG", quality=92)
            return output.getvalue(), picture.width, picture.height
    except (OSError, ValueError, Image.DecompressionBombError) as err:
        raise ClipDetectError("invalid_image") from err


class Detector:
    """Sends pictures to the detection server."""

    def __init__(self, hass: HomeAssistant, url: str, api_key: str | None) -> None:
        """Prepare the client."""
        self._hass = hass
        self._url = url.rstrip("/").removesuffix(DETECTION_PATH) + DETECTION_PATH
        self._api_key = api_key

    async def detect(
        self,
        content: bytes,
        objects: Iterable[str] = (),
        ignore: Iterable[Zone] = (),
        minimum: float = SCORE_FLOOR,
    ) -> tuple[bytes, list[Detection]]:
        """Return the picture as JPEG and what was found, best first.

        An empty list of objects means any object.
        """
        jpeg, width, height = await self._hass.async_add_executor_job(_as_jpeg, content)
        form = aiohttp.FormData()
        form.add_field("image", jpeg, filename="image.jpg", content_type="image/jpeg")
        form.add_field("min_confidence", str(min(SCORE_FLOOR, minimum)))
        if self._api_key:
            form.add_field("api_key", self._api_key)
        try:
            async with async_get_clientsession(self._hass).post(
                self._url,
                data=form,
                timeout=aiohttp.ClientTimeout(total=30),
                allow_redirects=False,
            ) as response:
                if response.status != 200:
                    raise ClipDetectError("server_status", status=response.status)
                text = bytearray()
                async for chunk in response.content.iter_chunked(1 << 16):
                    text += chunk
                    if len(text) > MAX_ANSWER_SIZE:
                        raise ClipDetectError("server_answer")
                answer = json.loads(text)
        except (TimeoutError, aiohttp.ClientError) as err:
            raise ClipDetectError("server_unreachable") from err
        except ValueError as err:
            raise ClipDetectError("server_answer") from err

        if not isinstance(answer, dict):
            raise ClipDetectError("server_answer")
        if not answer.get("success", True):
            raise ClipDetectError("server_error", error=answer.get("error") or "?")
        if "predictions" not in answer:
            raise ClipDetectError("server_answer")

        wanted = {name.casefold() for name in objects}
        zones = list(ignore)
        found = []
        try:
            for item in answer["predictions"] or []:
                label = str(item["label"])
                if wanted and label.casefold() not in wanted:
                    continue
                box = tuple(
                    int(item[key]) for key in ("x_min", "y_min", "x_max", "y_max")
                )
                if _inside(box, width, height, zones):
                    continue
                score = float(item["confidence"])
                if not math.isfinite(score):
                    raise ClipDetectError("server_answer")
                found.append(Detection(label, min(max(score, 0.0), 1.0), box))
        except (KeyError, TypeError, ValueError, OverflowError) as err:
            raise ClipDetectError("server_answer") from err
        found.sort(key=lambda item: item.score, reverse=True)
        return jpeg, found[:MAX_DETECTIONS]

    async def check(self) -> None:
        """Send a blank picture to verify address and answer."""

        def blank() -> bytes:
            output = io.BytesIO()
            Image.new("RGB", (320, 240), (110, 110, 110)).save(output, "JPEG")
            return output.getvalue()

        await self.detect(await self._hass.async_add_executor_job(blank))


def _inside(
    box: tuple[int, ...], width: int, height: int, zones: Iterable[Zone]
) -> bool:
    """Tell whether the box lies entirely within one of the zones."""
    left, top = box[0] / width * 100, box[1] / height * 100
    right, bottom = box[2] / width * 100, box[3] / height * 100
    return any(
        x1 <= left and right <= x2 and y1 <= top and bottom <= y2
        for x1, y1, x2, y2 in zones
    )
