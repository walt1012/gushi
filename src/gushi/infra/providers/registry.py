"""Single source of truth for model provider metadata.

Mirrors nanobot's provider registry (``ProviderSpec`` / ``PROVIDERS``): each
provider is described once — endpoint, model, credential env vars, and backend
— so factories, fallback ordering, and editorial routing read the same table.
"""

from __future__ import annotations

from dataclasses import dataclass

QIANFAN_ENDPOINT = "https://qianfan.baidubce.com/v2/ai_search/web_search"
GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
GEMINI_MODEL = "gemini-3.8-flash"
OPENROUTER_ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_MODEL = "openrouter/free"
KILO_ENDPOINT = "https://ai-gateway.kilo.ai/api/v1/chat/completions"
KILO_MODEL = "kilo-auto/free"
GROQ_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = "qwen/qwen3.8-27b"
CLOUDFLARE_ENDPOINT_TEMPLATE = (
    "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}"
)
CLOUDFLARE_MODEL = "@cf/qwen/qwen3.8-27b"


@dataclass(frozen=True)
class ProviderSpec:
    """Static description of one provider."""

    id: str
    name: str
    env_key: str
    endpoint: str
    model: str = ""
    backend: str = "openai_compat"
    account_env_key: str = ""
    # Whether the endpoint accepts OpenAI's response_format=json_schema field.
    supports_response_format: bool = False
    # Whether the endpoint accepts a gateway-specific `provider` request hint.
    supports_provider_param: bool = False


PROVIDERS: tuple[ProviderSpec, ...] = (
    ProviderSpec(
        id="qianfan",
        name="Qianfan",
        env_key="QIANFAN_API_KEY",
        endpoint=QIANFAN_ENDPOINT,
        backend="qianfan",
    ),
    ProviderSpec(
        id="gemini",
        name="Google AI Studio",
        env_key="GEMINI_API_KEY",
        endpoint=GEMINI_ENDPOINT,
        model=GEMINI_MODEL,
        backend="gemini",
        supports_response_format=True,
    ),
    ProviderSpec(
        id="openrouter",
        name="OpenRouter",
        env_key="OPENROUTER_API_KEY",
        endpoint=OPENROUTER_ENDPOINT,
        model=OPENROUTER_MODEL,
        backend="openrouter",
        supports_provider_param=True,
    ),
    ProviderSpec(
        id="kilo",
        name="Kilo",
        env_key="KILO_API_KEY",
        endpoint=KILO_ENDPOINT,
        model=KILO_MODEL,
        backend="kilo",
    ),
    ProviderSpec(
        id="groq",
        name="Groq",
        env_key="GROQ_API_KEY",
        endpoint=GROQ_ENDPOINT,
        model=GROQ_MODEL,
        backend="groq",
    ),
    ProviderSpec(
        id="cloudflare",
        name="Cloudflare",
        env_key="CLOUDFLARE_API_KEY",
        endpoint=CLOUDFLARE_ENDPOINT_TEMPLATE,
        model=CLOUDFLARE_MODEL,
        backend="cloudflare",
        account_env_key="CLOUDFLARE_ACCOUNT_ID",
    ),
)


def find_provider(identifier: str) -> ProviderSpec | None:
    """Look up a provider by id or display name (case-insensitive)."""
    needle = identifier.strip().casefold()
    if not needle:
        return None
    for spec in PROVIDERS:
        if needle in (spec.id.casefold(), spec.name.casefold()):
            return spec
    return None


def require_provider(identifier: str) -> ProviderSpec:
    """Return the provider spec or raise a clear configuration error."""
    spec = find_provider(identifier)
    if spec is None:
        known = ", ".join(item.id for item in PROVIDERS)
        raise KeyError(f"Unknown provider {identifier!r}; known: {known}")
    return spec


__all__ = [
    "CLOUDFLARE_ENDPOINT_TEMPLATE",
    "CLOUDFLARE_MODEL",
    "GEMINI_ENDPOINT",
    "GEMINI_MODEL",
    "GROQ_ENDPOINT",
    "GROQ_MODEL",
    "KILO_ENDPOINT",
    "KILO_MODEL",
    "OPENROUTER_ENDPOINT",
    "OPENROUTER_MODEL",
    "PROVIDERS",
    "ProviderSpec",
    "QIANFAN_ENDPOINT",
    "find_provider",
    "require_provider",
]
