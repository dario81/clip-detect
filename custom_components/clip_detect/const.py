"""Constants for Clip Detect."""

from typing import Final

DOMAIN: Final = "clip_detect"

CONF_ANNOTATE: Final = "annotate"
CONF_CONFIDENCE: Final = "confidence"
CONF_FOLDER: Final = "folder"
CONF_FRAME_RATE: Final = "frame_rate"
CONF_FRAME_WIDTH: Final = "frame_width"
CONF_IGNORE_ZONES: Final = "ignore_zones"
CONF_OBJECTS: Final = "objects"
CONF_RETENTION: Final = "retention_days"
CONF_SAVE: Final = "save"
CONF_STOP_CONFIDENCE: Final = "stop_confidence"

SAVE_ALWAYS: Final = "always"
SAVE_DETECTED: Final = "detected"
SAVE_NEVER: Final = "never"
SAVE_MODES: Final = [SAVE_DETECTED, SAVE_ALWAYS, SAVE_NEVER]

SUBENTRY_CAMERA: Final = "camera"

MAX_PIXELS: Final = 50_000_000  # an 8K picture has 33 million

COMMON_OBJECTS: Final = [
    "person",
    "bicycle",
    "car",
    "motorcycle",
    "bus",
    "truck",
    "bird",
    "cat",
    "dog",
    "horse",
]

DEFAULTS: Final = {
    CONF_OBJECTS: ["person"],
    CONF_CONFIDENCE: 50,
    CONF_STOP_CONFIDENCE: 80,
    CONF_FRAME_RATE: 1.0,
    CONF_FRAME_WIDTH: 1280,
    CONF_ANNOTATE: True,
    CONF_SAVE: SAVE_DETECTED,
    CONF_FOLDER: DOMAIN,
    CONF_RETENTION: 7,
}
