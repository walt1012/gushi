"""Groq provider for history-event generation.

Groq is an LLM inference API. This module uses its /chat/completions endpoint
to generate candidate events when Qianfan is unavailable or returns no events.
"""

from gushi.infra.providers.base import BaseProvider

GROQ_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
GROQ_RATE_LIMIT = {"max_rpm": 9, "min_interval": 7.0}
GROQ_MODELS = ("qwen/qwen3.8-27b",)


class GroqProvider(BaseProvider):
    ENDPOINT = GROQ_ENDPOINT
    RATE_LIMIT = GROQ_RATE_LIMIT
    MODELS = GROQ_MODELS
    PROVIDER_NAME = "Groq"
