"""Build provider instances from registry metadata."""

from __future__ import annotations

from gushi.infra.providers.base import BaseProvider
from gushi.infra.providers.registry import ProviderSpec, require_provider
from gushi.infra.utils.env import get_env


def _provider_class(spec: ProviderSpec) -> type[BaseProvider]:
    if spec.backend == "cloudflare":
        from gushi.infra.providers.cloudflare import CloudflareProvider

        return CloudflareProvider
    if spec.backend == "qianfan":
        from gushi.infra.providers.qianfan import QianfanProvider

        return QianfanProvider
    if spec.backend == "gemini":
        from gushi.infra.providers.gemini import GeminiProvider

        return GeminiProvider
    if spec.backend == "openrouter":
        from gushi.infra.providers.openrouter import OpenRouterProvider

        return OpenRouterProvider
    if spec.backend == "kilo":
        from gushi.infra.providers.kilo import KiloProvider

        return KiloProvider
    if spec.backend == "groq":
        from gushi.infra.providers.groq import GroqProvider

        return GroqProvider
    raise KeyError(f"Unsupported provider backend {spec.backend!r}")


def create_provider(
    identifier: str | ProviderSpec,
    *,
    max_total: float = 120.0,
    key: str | None = None,
) -> BaseProvider:
    """Create one provider using its registry spec and environment keys."""
    spec = identifier if isinstance(identifier, ProviderSpec) else require_provider(identifier)
    resolved_key = get_env(spec.env_key) if key is None else key
    provider_cls = _provider_class(spec)
    if spec.account_env_key:
        account_id = get_env(spec.account_env_key)
        return provider_cls(resolved_key, account_id, max_total=max_total)
    return provider_cls(resolved_key, max_total=max_total)


__all__ = ["create_provider"]
