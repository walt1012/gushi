"""Groq provider."""

from gushi.infra.providers.base import BaseProvider
from gushi.infra.providers.registry import GROQ_ENDPOINT, GROQ_MODEL


class GroqProvider(BaseProvider):
    """Groq provider for history-event generation."""

    ENDPOINT = GROQ_ENDPOINT
    MODEL = GROQ_MODEL
    PROVIDER_NAME = "Groq"


__all__ = ["GroqProvider", "GROQ_ENDPOINT", "GROQ_MODEL"]
