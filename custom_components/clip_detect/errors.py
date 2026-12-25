"""Errors raised by Clip Detect."""

from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN


class ClipDetectError(HomeAssistantError):
    """An error whose text comes from the translations."""

    def __init__(self, key: str, **placeholders: object) -> None:
        """Store the translation key and its placeholders."""
        super().__init__(
            translation_domain=DOMAIN,
            translation_key=key,
            translation_placeholders={k: str(v) for k, v in placeholders.items()},
        )
        self.key = key


class RetryableError(ClipDetectError):
    """A download error that may go away by trying again."""
