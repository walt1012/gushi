"""Build provider instances from registry metadata."""

from __future__ import annotations

from gushi.infra.providers.base import BaseProvider
from gushi.infra.providers.registry import ProviderSpec, require_provider
from gushi.infra.utils.env import get_env


def create_provider(
    identifier: str | ProviderSpec,
    *,
    max_total: float = 120.0,
    key: str | None = None,
) -> BaseProvider:
    """Create one provider using its registry spec and environment keys."""
    spec = identifier if isinstance(identifier, ProviderSpec) else require_provider(identifier)
    resolved_key = get_env(spec.env_key) if key is None else key
    if spec.backend == "cloudflare":
        from gushi.infra.providers.cloudflare import CloudflareProvider

        return CloudflareProvider(
            resolved_key,
            get_env(spec.account_env_key),
            max_total=max_total,
        )
    if spec.backend == "qianfan":
        from gushi.infra.providers.qianfan import QianfanProvider

        return QianfanProvider(resolved_key, max_total=max_total)
    from gushi.infra.providers.openai_compat import OpenAICompatProvider

    return OpenAICompatProvider(resolved_key, spec, max_total=max_total)


__all__ = ["create_provider"]
