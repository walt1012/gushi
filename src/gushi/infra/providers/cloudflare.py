"""Cloudflare Workers AI provider."""

from typing import Any

from gushi.infra.providers.base import BaseProvider

CLOUDFLARE_ENDPOINT_TEMPLATE = (
    "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}"
)
CLOUDFLARE_MODEL = "@cf/qwen/qwen3.8-27b"


class CloudflareProvider(BaseProvider):
    """Cloudflare Workers AI provider."""

    ENDPOINT = CLOUDFLARE_ENDPOINT_TEMPLATE
    MODEL = CLOUDFLARE_MODEL
    PROVIDER_NAME = "Cloudflare"

    def __init__(
        self, key: str, account_id: str | None = None, *, max_total: float = 120.0
    ) -> None:
        super().__init__(key, max_total=max_total)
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
        return result.get("response", "{}") if isinstance(result, dict) else "{}"


__all__ = ["CloudflareProvider", "CLOUDFLARE_ENDPOINT_TEMPLATE", "CLOUDFLARE_MODEL"]
