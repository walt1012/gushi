"""Kilo provider.

Kilo is primarily an LLM chat API. This module uses its /chat/completions
endpoint to generate search-result-like JSON when Qianfan is unavailable or
misconfigured. URLs are validated before being returned.

Unlike Qianfan (a dedicated search API that calls a real search engine),
Kilo generates results from the model's own knowledge via chat completion,
so returned URLs may be invalid or unreachable.

Pure infrastructure client -- business prompts live in the caller.
"""

from gushi.infra.providers.base import BaseProvider

# Kilo AI Gateway (official endpoint per https://kilo.ai/docs/gateway)
KILO_ENDPOINT = "https://ai-gateway.kilo.ai/api/v1/chat/completions"
KILO_RATE_LIMIT = {"max_rpm": 10, "min_interval": 6.0}

KILO_SEARCH_MODELS = ("kilo-auto/free",)
# Editorial model specs: (model id, reasoning effort).
KILO_MODELS = (("nvidia/nemotron-3.5-super-vl:free", None),)


class KiloProvider(BaseProvider):
    ENDPOINT = KILO_ENDPOINT
    RATE_LIMIT = KILO_RATE_LIMIT
    MODELS = KILO_SEARCH_MODELS
    DEFAULT_MODEL = KILO_SEARCH_MODELS[0]
    PROVIDER_NAME = "Kilo"
