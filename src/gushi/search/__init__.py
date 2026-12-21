"""Search providers (Qianfan, Groq, Kilo, Fallback)."""

from gushi.search.base import (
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
from gushi.search.fallback import FallbackSearch
from gushi.search.groqsearch import GROQ_MODELS, GroqSearch
from gushi.search.kilosearch import KILO_SEARCH_MODELS, KiloSearch
from gushi.search.openroutersearch import OPENROUTER_SEARCH_MODELS, OpenRouterSearch
from gushi.search.qianfan import (
    QUERIES,
    Search,
    article_body,
    find_news,
    grams,
    news_queries,
    read_report,
)
from gushi.utils import channel_for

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
    "Search",
    "news_queries",
    "article_body",
    "read_report",
    "find_news",
    "grams",
    "QUERIES",
    "KiloSearch",
    "KILO_SEARCH_MODELS",
    "GroqSearch",
    "GROQ_MODELS",
    "OpenRouterSearch",
    "OPENROUTER_SEARCH_MODELS",
    "FallbackSearch",
]
