"""Google AI Studio (Gemini) provider."""

from gushi.infra.providers.base import BaseProvider

GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
GEMINI_MODEL = "gemini-3.8-flash"


class GeminiProvider(BaseProvider):
    """Google AI Studio (Gemini) provider."""

    ENDPOINT = GEMINI_ENDPOINT
    MODEL = GEMINI_MODEL
    PROVIDER_NAME = "Google AI Studio"


__all__ = ["GeminiProvider", "GEMINI_ENDPOINT", "GEMINI_MODEL"]
