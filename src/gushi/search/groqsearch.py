"""Groq search fallback for Qianfan.

Groq is an LLM inference API. This module uses its /chat/completions endpoint
to generate search-result-like JSON when Qianfan is unavailable or empty.
"""

from typing import Any

from gushi.search.base import BaseSearch

ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"

GROQ_MODELS = (
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
)


class GroqSearch(BaseSearch):
    ENDPOINT = ENDPOINT
    MODELS = GROQ_MODELS
    PROVIDER_NAME = "Groq"
    # Groq in Actions often hangs silently - use shorter read timeout
    READ_TIMEOUT = 15
    # Groq free tier limits output tokens per minute (OTPM). Keep max_tokens
    # small for history search queries which only need short answers.
    MAX_TOKENS = 512
    # Allow override via GROQ_MODELS env var (comma/semicolon/space separated)
    # DEFAULT_MODEL = GROQ_MODELS[0]  # Inherited from BaseSearch

    def _make_payload(self, model: str, system_prompt: str, query: str) -> dict[str, Any]:
        payload = super()._make_payload(model, system_prompt, query)
        payload["max_tokens"] = self.MAX_TOKENS
        return payload