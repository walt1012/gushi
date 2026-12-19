import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

"""Kilo search fallback for Qianfan.

Kilo is primarily an LLM chat API. This module uses its /chat/completions
endpoint to generate search-result-like JSON when Qianfan is unavailable or
misconfigured. URLs are validated before being returned.
"""

from gushi.search.base import BaseSearch

# Kilo AI Gateway (official endpoint per https://kilo.ai/docs/gateway)
ENDPOINT = "https://ai-gateway.kilo.ai/api/v1/chat/completions"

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
