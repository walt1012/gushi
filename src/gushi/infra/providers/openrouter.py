"""OpenRouter provider."""

from gushi.infra.providers.base import BaseProvider

OPENROUTER_ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_MODEL = "openrouter/free"


class OpenRouterProvider(BaseProvider):
    """OpenRouter provider."""

    ENDPOINT = OPENROUTER_ENDPOINT
    MODEL = OPENROUTER_MODEL
    PROVIDER_NAME = "OpenRouter"


__all__ = [
    "OpenRouterProvider",
    "OPENROUTER_ENDPOINT",
    "OPENROUTER_MODEL",
]
