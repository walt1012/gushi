"""OpenRouter provider.

OpenRouter is a general LLM chat API. This module uses its /chat/completions
endpoint to generate search-result-like JSON when both Qianfan and Kilo are
unavailable or return no results.  Like Kilo, OpenRouter supports merged
multi-intent queries via the merged-search mixin, batching several failed
Qianfan queries into a single LLM call to save free-tier API quota.

Results are generated from the model's own knowledge; returned URLs are
validated but may still be invalid or unreachable.

Pure infrastructure client -- business prompts live in the caller.
"""

from typing import Any

from gushi.infra.providers.base import BaseProvider

OPENROUTER_ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_RATE_LIMIT = {"max_rpm": 8, "min_interval": 8.0}

# OpenRouter models suitable for lightweight search-result generation.
OPENROUTER_SEARCH_MODELS = ("openrouter/free",)
# Editorial model specs: (model id, reasoning effort).
OPENROUTER_MODELS = (("openrouter/free", None),)


class OpenRouterProvider(BaseProvider):
    ENDPOINT = OPENROUTER_ENDPOINT
    RATE_LIMIT = OPENROUTER_RATE_LIMIT
    MODELS = OPENROUTER_SEARCH_MODELS
    DEFAULT_MODEL = OPENROUTER_SEARCH_MODELS[0]
    PROVIDER_NAME = "OpenRouter"


def apply_openrouter_payload(payload: dict[str, Any], effort: str | None) -> None:
    """Apply OpenRouter-specific request fields to a chat payload."""
    payload["provider"] = {"require_parameters": True}
    if effort is not None:
        payload["reasoning"] = {"effort": effort, "exclude": True}
