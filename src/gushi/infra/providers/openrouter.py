"""OpenRouter provider."""

from gushi.infra.providers.base import BaseProvider
from gushi.infra.providers.registry import OPENROUTER_ENDPOINT, OPENROUTER_MODEL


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
