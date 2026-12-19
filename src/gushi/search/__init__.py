"""Search providers (Qianfan, Groq, Kilo, Fallback)."""

from gushi.search.base import (
    BaseSearch,
    MAX_CALLS,
    MAX_SECONDS,
    CONNECT_TIMEOUT,
    READ_TIMEOUT,
    USER_AGENT,
    SITES,
    clean,
    public_url,
    channel_for,
    SEARCH_SYSTEM_PROMPT,
)
from gushi.search.qianfan import Search, news_queries, article_body, read_report, find_news, grams, QUERIES
from gushi.search.kilosearch import KiloSearch, KILO_SEARCH_MODELS
from gushi.search.openroutersearch import OpenRouterSearch, OPENROUTER_SEARCH_MODELS
from gushi.search.groqsearch import GroqSearch, GROQ_MODELS
from gushi.search.fallback import FallbackSearch

__all__ = [
    "BaseSearch",
    "MAX_CALLS",
    "MAX_SECONDS",
    "CONNECT_TIMEOUT",
    "READ_TIMEOUT",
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
