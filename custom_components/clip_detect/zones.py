"""Rectangles of the picture in which detections are ignored."""

from __future__ import annotations

import voluptuous as vol

type Zone = tuple[float, float, float, float]


def parse_zone(value: object) -> Zone:
    """Turn "x1,y1,x2,y2" (percentages, 0-100) into four numbers."""
    parts = value if isinstance(value, list | tuple) else str(value).split(",")
    try:
        numbers = tuple(float(part) for part in parts)
    except (TypeError, ValueError) as err:
        raise vol.Invalid("expected x1,y1,x2,y2") from err
    if len(numbers) != 4:
        raise vol.Invalid("expected x1,y1,x2,y2")
    x1, y1, x2, y2 = numbers
    if not (0 <= x1 < x2 <= 100 and 0 <= y1 < y2 <= 100):
        raise vol.Invalid("expected 0-100 with x1 < x2 and y1 < y2")
    return numbers
