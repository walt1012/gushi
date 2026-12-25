"""Groq provider for history-event generation.

Groq is an LLM inference API. This module uses its /chat/completions endpoint
to generate candidate events when Qianfan is unavailable or returns no events.
"""

from typing import Any

from gushi.infra.providers.base import BaseProvider

GROQ_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
GROQ_RATE_LIMIT = {"max_rpm": 9, "min_interval": 7.0}
GROQ_MODELS = ("qwen/qwen3.8-27b",)


class GroqProvider(BaseProvider):
    ENDPOINT = GROQ_ENDPOINT
    RATE_LIMIT = GROQ_RATE_LIMIT
    MODELS = GROQ_MODELS
    PROVIDER_NAME = "Groq"

    def __init__(self, key: str, *, max_tokens: int = 768, max_total: float = 120.0) -> None:
        super().__init__(key, max_total=max_total)
        # Business-level output cap for history event generation.
        self.max_tokens = max_tokens

    def _make_payload(self, model: str, system_prompt: str, query: str) -> dict[str, Any]:
        payload = super()._make_payload(model, system_prompt, query)
        payload["max_tokens"] = self.max_tokens
        return payload
