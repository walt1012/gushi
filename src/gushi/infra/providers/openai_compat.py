"""OpenAI-compatible provider driven by a registry ProviderSpec."""

from __future__ import annotations

from gushi.infra.providers.base import BaseProvider
from gushi.infra.providers.registry import ProviderSpec


class OpenAICompatProvider(BaseProvider):
    """Transport for OpenAI-compatible chat/search endpoints."""

    def __init__(self, key: str, spec: ProviderSpec, *, max_total: float = 120.0) -> None:
        self.spec = spec
        self.ENDPOINT = spec.endpoint
        self.MODEL = spec.model
        self.PROVIDER_NAME = spec.name
        super().__init__(key, max_total=max_total)


__all__ = ["OpenAICompatProvider"]
