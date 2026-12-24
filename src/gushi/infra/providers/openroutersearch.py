"""OpenRouter search fallback for Kilo.

OpenRouter is a general LLM chat API. This module uses its /chat/completions
endpoint to generate search-result-like JSON when both Qianfan and Kilo are
unavailable or return no results.  Like Kilo, OpenRouter supports merged
multi-intent queries via the merged-search mixin, batching several failed
Qianfan queries into a single LLM call to save free-tier API quota.

Results are generated from the model's own knowledge; returned URLs are
validated but may still be invalid or unreachable.

Pure infrastructure client -- business prompts live in the caller.
"""

from gushi.infra.config import OPENROUTER_ENDPOINT
from gushi.infra.providers.base import BaseSearch

# OpenRouter models suitable for lightweight search-result generation.
OPENROUTER_SEARCH_MODELS = ("openrouter/free",)


class OpenRouterSearch(BaseSearch):
    ENDPOINT = OPENROUTER_ENDPOINT
    MODELS = OPENROUTER_SEARCH_MODELS
    DEFAULT_MODEL = OPENROUTER_SEARCH_MODELS[0]
    PROVIDER_NAME = "OpenRouter"
