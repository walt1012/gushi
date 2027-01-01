"""Cloudflare Workers AI provider."""

from typing import Any

from gushi.providers.base import BaseProvider
from gushi.providers.registry import CLOUDFLARE_ENDPOINT_TEMPLATE, CLOUDFLARE_MODEL


class CloudflareProvider(BaseProvider):
    """Cloudflare Workers AI provider."""

    ENDPOINT = CLOUDFLARE_ENDPOINT_TEMPLATE
    MODEL = CLOUDFLARE_MODEL
    PROVIDER_NAME = "Cloudflare"

    def __init__(
        self,
        key: str,
        account_id: str | None = None,
        *,
        max_total: float = 120.0,
        retries: int | None = None,
    ) -> None:
        super().__init__(key, max_total=max_total, retries=retries)
        self.account_id = account_id or ""

    def _endpoint(self) -> str:
        return self.ENDPOINT.format(account_id=self.account_id, model=self.MODEL)

    def _make_payload(self, model: str, system_prompt: str, query: str) -> dict[str, Any]:
        payload = super()._make_payload(model, system_prompt, query)
        payload.pop("model", None)
        return payload

    def _parse_response(self, response) -> str:
        data = response.json()
        result = data.get("result", {})
        if not isinstance(result, dict):
            return "{}"
        if isinstance(result.get("response"), str):
            return result["response"]
        choices = result.get("choices")
        if isinstance(choices, list) and choices:
            message = choices[0].get("message") if isinstance(choices[0], dict) else None
            content = message.get("content") if isinstance(message, dict) else None
            return content if isinstance(content, str) else "{}"
        return "{}"


__all__ = ["CloudflareProvider", "CLOUDFLARE_ENDPOINT_TEMPLATE", "CLOUDFLARE_MODEL"]
