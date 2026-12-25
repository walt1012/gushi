"""Cloudflare Workers AI provider via OpenAI-compatible chat completions endpoint."""

from typing import Any

from gushi.infra.providers.base import (  # noqa: F401
    MAX_CALLS,
    MAX_SECONDS,
    BaseSearch,
    clean,
    public_url,
)

ENDPOINT_TEMPLATE = "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}"


class Search(BaseSearch):
    """Cloudflare Workers AI provider via OpenAI-compatible chat completions.

    Pure infrastructure client -- no business prompts or fallback logic.
    Callers supply the system prompt via ``BaseSearch.query``.
    """

    PROVIDER_NAME = "Cloudflare"
    MODELS = ("@cf/qwen/qwen3.8-27b",)
    CONNECT_TIMEOUT = 5
    # Cloudflare Workers AI free tier is slow on large batch normalize requests
    MAX_TOTAL = 300.0
    IDLE_TIMEOUT = 30.0

    def __init__(self, key: str, account_id: str | None = None) -> None:
        super().__init__(key)
        self.account_id = account_id or ""
        self.stats: dict[str, Any] = {}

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

    def query(
        self, channel: str, query: str, system_prompt: str | None = None
    ) -> list[dict[str, Any]]:
        # Cloudflare Workers AI requires the model in the URL path: /ai/run/{model}
        model = self._current_model()
        self.ENDPOINT = ENDPOINT_TEMPLATE.format(account_id=self.account_id, model=model)
        # Cloudflare is a chat-completion endpoint, not a real search engine.
        # Delegate to BaseSearch.query which applies the caller-supplied prompt.
        return super().query(channel, query, system_prompt=system_prompt)


__all__ = [
    "Search",
    "ENDPOINT_TEMPLATE",
]
