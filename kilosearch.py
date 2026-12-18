"""Kilo search fallback for Qianfan.

Kilo is primarily an LLM chat API. This module uses its /chat/completions
endpoint to generate search-result-like JSON when Qianfan is unavailable or
misconfigured. URLs are validated before being returned.
"""

from search_base import BaseSearch

ENDPOINT = "https://api.kilo.ai/api/gateway/chat/completions"

KILO_SEARCH_MODELS = (
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "nvidia/nemotron-3.5-super-vl:free",
    "kilo-auto/free",
)


class KiloSearch(BaseSearch):
    ENDPOINT = ENDPOINT
    MODELS = KILO_SEARCH_MODELS
    DEFAULT_MODEL = KILO_SEARCH_MODELS[0]
    PROVIDER_NAME = "Kilo"
