"""Search providers (Qianfan, Groq, Kilo, Cloudflare, Fallback)."""

from gushi.infra.providers.base import (
    CONNECT_TIMEOUT,
    MAX_CALLS,
    MAX_SECONDS,
    SEARCH_SYSTEM_PROMPT,
    SITES,
    USER_AGENT,
    BaseSearch,
    clean,
    public_url,
)
from gushi.infra.providers.cloudflare import ENDPOINT_TEMPLATE
from gushi.infra.providers.cloudflare import Search as CloudflareSearch
from gushi.infra.providers.fallback import FallbackSearch
from gushi.infra.providers.groqsearch import GROQ_MODELS, GroqSearch
from gushi.infra.providers.kilosearch import KILO_SEARCH_MODELS, KiloSearch
from gushi.infra.providers.openroutersearch import OPENROUTER_SEARCH_MODELS, OpenRouterSearch
from gushi.infra.providers.qianfan import QUERIES
from gushi.infra.providers.qianfan import Search as QianfanSearch
from gushi.infra.utils import channel_for

__all__ = [
    "BaseSearch",
    "MAX_CALLS",
    "MAX_SECONDS",
    "CONNECT_TIMEOUT",
    "USER_AGENT",
    "SITES",
    "clean",
    "public_url",
    "channel_for",
    "SEARCH_SYSTEM_PROMPT",
    "QianfanSearch",
    "QUERIES",
    "KiloSearch",
    "KILO_SEARCH_MODELS",
    "GroqSearch",
    "GROQ_MODELS",
    "OpenRouterSearch",
    "OPENROUTER_SEARCH_MODELS",
    "CloudflareSearch",
    "ENDPOINT_TEMPLATE",
    "FallbackSearch",
]

# Aliases for backward compatibility
Search = QianfanSearch
