"""Groq provider."""

from gushi.infra.providers.base import BaseProvider

GROQ_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = "qwen/qwen3.8-27b"


class GroqProvider(BaseProvider):
    """Groq provider for history-event generation."""

    ENDPOINT = GROQ_ENDPOINT
    MODEL = GROQ_MODEL
    PROVIDER_NAME = "Groq"


__all__ = ["GroqProvider", "GROQ_ENDPOINT", "GROQ_MODEL"]
