"""Model providers (Qianfan, Groq, Kilo, OpenRouter, Cloudflare, Gemini)."""

from typing import Any

from gushi.infra.providers.base import BaseProvider, Provider
from gushi.infra.providers.cloudflare import CloudflareProvider
from gushi.infra.providers.gemini import (
    DEFAULT_GEMINI_MODELS,
    GEMINI_ENDPOINT,
    GEMINI_RATE_LIMIT,
    apply_gemini_payload,
)
from gushi.infra.providers.groq import GROQ_MODELS, GroqProvider
from gushi.infra.providers.kilo import (
    KILO_ENDPOINT,
    KILO_MODELS,
    KILO_SEARCH_MODELS,
    KiloProvider,
)
from gushi.infra.providers.openrouter import (
    OPENROUTER_ENDPOINT,
    OPENROUTER_MODELS,
    OPENROUTER_SEARCH_MODELS,
    OpenRouterProvider,
    apply_openrouter_payload,
)
from gushi.infra.providers.qianfan import QianfanProvider

RATE_LIMITS: dict[str, dict[str, float]] = {
    QianfanProvider.ENDPOINT: QianfanProvider.RATE_LIMIT,
    GroqProvider.ENDPOINT: GroqProvider.RATE_LIMIT,
    KiloProvider.ENDPOINT: KiloProvider.RATE_LIMIT,
    OpenRouterProvider.ENDPOINT: OpenRouterProvider.RATE_LIMIT,
    GEMINI_ENDPOINT: GEMINI_RATE_LIMIT,
}
DEFAULT_RATE_LIMIT = BaseProvider.RATE_LIMIT


def rate_limit_for(endpoint: str) -> dict[str, float]:
    """Return the rate-limit configuration for a provider endpoint."""
    return RATE_LIMITS.get(endpoint, DEFAULT_RATE_LIMIT)


def apply_editorial_payload(
    payload: dict[str, Any], endpoint: str, model: str, effort: str | None
) -> None:
    """Apply provider-specific request fields for editorial drafting."""
    if endpoint == GEMINI_ENDPOINT:
        apply_gemini_payload(payload, model)
    elif endpoint == OPENROUTER_ENDPOINT:
        apply_openrouter_payload(payload, effort)


__all__ = [
    "BaseProvider",
    "Provider",
    "QianfanProvider",
    "GroqProvider",
    "GROQ_MODELS",
    "KiloProvider",
    "KILO_MODELS",
    "KILO_SEARCH_MODELS",
    "KILO_ENDPOINT",
    "OpenRouterProvider",
    "OPENROUTER_MODELS",
    "OPENROUTER_SEARCH_MODELS",
    "OPENROUTER_ENDPOINT",
    "CloudflareProvider",
    "GEMINI_ENDPOINT",
    "DEFAULT_GEMINI_MODELS",
    "RATE_LIMITS",
    "rate_limit_for",
    "apply_editorial_payload",
]
