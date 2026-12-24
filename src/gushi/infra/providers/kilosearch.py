"""Kilo search fallback for Qianfan.

Kilo is primarily an LLM chat API. This module uses its /chat/completions
endpoint to generate search-result-like JSON when Qianfan is unavailable or
misconfigured. URLs are validated before being returned.

Unlike Qianfan (a dedicated search API that calls a real search engine),
Kilo generates results from the model's own knowledge via chat completion,
so returned URLs may be invalid or unreachable.

Pure infrastructure client -- business prompts live in the caller.
"""

from gushi.infra.providers.base import BaseSearch

# Kilo AI Gateway (official endpoint per https://kilo.ai/docs/gateway)
ENDPOINT = "https://ai-gateway.kilo.ai/api/v1/chat/completions"

KILO_SEARCH_MODELS = ("kilo-auto/free",)


class KiloSearch(BaseSearch):
    ENDPOINT = ENDPOINT
    MODELS = KILO_SEARCH_MODELS
    DEFAULT_MODEL = KILO_SEARCH_MODELS[0]
    PROVIDER_NAME = "Kilo"
