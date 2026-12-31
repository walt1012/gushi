"""Google AI Studio (Gemini) provider."""

from gushi.infra.providers.base import BaseProvider
from gushi.infra.providers.registry import GEMINI_ENDPOINT, GEMINI_MODEL


class GeminiProvider(BaseProvider):
    """Google AI Studio (Gemini) provider."""

    ENDPOINT = GEMINI_ENDPOINT
    MODEL = GEMINI_MODEL
    PROVIDER_NAME = "Google AI Studio"


__all__ = ["GeminiProvider", "GEMINI_ENDPOINT", "GEMINI_MODEL"]
