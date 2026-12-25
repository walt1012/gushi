"""Cloudflare Workers AI provider via OpenAI-compatible chat completions endpoint."""

from typing import Any

from gushi.infra.providers.base import BaseProvider

ENDPOINT_TEMPLATE = "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}"
CLOUDFLARE_RATE_LIMIT = {"max_rpm": 10, "min_interval": 6.0}


class CloudflareProvider(BaseProvider):
    """Cloudflare Workers AI provider via OpenAI-compatible chat completions.

    Pure infrastructure client -- no business prompts or fallback logic.
    Callers supply the system prompt via ``BaseProvider.query``.
    """

    PROVIDER_NAME = "Cloudflare"
    MODELS = ("@cf/qwen/qwen3.8-27b",)
    RATE_LIMIT = CLOUDFLARE_RATE_LIMIT
    CONNECT_TIMEOUT = 5
    # Cloudflare Workers AI free tier is slow on large batch normalize requests
    MAX_TOTAL = 300.0
    IDLE_TIMEOUT = 30.0

    def __init__(self, key: str, account_id: str | None = None) -> None:
        super().__init__(key)
        self.account_id = account_id or ""

    def _make_payload(self, model: str, system_prompt: str, query: str) -> dict[str, Any]:
        return {
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"查询：{query}"},
            ],
        }

    def _parse_response(self, response) -> str:
        data = response.json()
        result = data.get("result", {})
        return result.get("response", "{}") if isinstance(result, dict) else "{}"

    def _endpoint(self) -> str:
        # Cloudflare Workers AI requires the model in the URL path: /ai/run/{model}
        return ENDPOINT_TEMPLATE.format(account_id=self.account_id, model=self._current_model())


__all__ = [
    "CloudflareProvider",
    "ENDPOINT_TEMPLATE",
    "CLOUDFLARE_RATE_LIMIT",
]
