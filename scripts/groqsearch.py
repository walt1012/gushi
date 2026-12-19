import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

"""Groq search fallback for Qianfan.

Groq is an LLM inference API. This module uses its /chat/completions endpoint
to generate search-result-like JSON when Qianfan is unavailable or empty.
"""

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
    # Allow override via GROQ_MODELS env var (comma/semicolon/space separated)
    # DEFAULT_MODEL = GROQ_MODELS[0]  # Inherited from BaseSearch