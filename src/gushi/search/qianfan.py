"""Qianfan web search provider using the official AI Search API."""

import json
from pathlib import Path
from time import monotonic
from typing import Any
from urllib.parse import urlsplit

from gushi.config import LOCAL_PATTERN as LOCAL
from gushi.config import NOISE_PATTERN as NOISE
from gushi.config import SITES

# Re-exported for backward compatibility (tests import these from qianfan).
from gushi.search.base import (  # noqa: F401
    MAX_CALLS,
    MAX_SECONDS,
    BaseSearch,
    clean,
    public_url,
)
from gushi.services.fetch import article_body
from gushi.services.news_discovery import find_news, news_queries, read_report

# Re-exported for backward compatibility via gushi.search.__init__.
from gushi.utils import (
    channel_for,
    grams,  # noqa: F401
)

ENDPOINT = "https://qianfan.baidubce.com/v2/ai_search/web_search"
QUERIES = json.loads(
    (Path(__file__).resolve().parent / "search_queries.json").read_text(encoding="utf-8")
)
MIN_PARAGRAPH_LEN = 14


class Search(BaseSearch):
    """Qianfan web search provider using the official AI Search API."""

    ENDPOINT = ENDPOINT
    PROVIDER_NAME = "Qianfan"
    MODELS = ()
    CONNECT_TIMEOUT = 5

    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.stats: dict[str, Any] = {}

    def query(self, channel: str, query: str) -> list[dict[str, Any]]:
        stats = self.stats.setdefault(channel, {"calls": 0, "hits": 0, "errors": 0})
        if not self._rate_limit_check(channel, stats):
            return []

        payload = {
            "messages": [{"role": "user", "content": query}],
            "search_source": "baidu_search_v2",
            "edition": "standard",
            "resource_type_filter": [{"type": "web", "top_k": 20}],
        }
        if channel != "history":
            payload["search_recency_filter"] = "week"
        if channel in SITES:
            payload["search_filter"] = {"match": {"site": [SITES[channel]]}}

        started = monotonic()

        def parse_success(response, channel: str, started: float, stats: dict) -> list[dict[str, Any]]:
            data = response.json()
            if (
                not isinstance(data, dict)
                or data.get("error_code")
                or not isinstance(data.get("references", []), list)
            ):
                raise ValueError("Search API error")
            results = []
            for ref in data.get("references", []):
                if not isinstance(ref, dict) or not (url := public_url(ref.get("url"))):
                    continue
                host = urlsplit(url).hostname
                if channel in SITES and channel_for(host) != channel:
                    continue
                results.append(
                    {
                        "url": url,
                        "host": host,
                        "source": clean(ref.get("website")) or host,
                        "title": clean(ref.get("title"))[:140],
                        "text": clean(ref.get("snippet") or ref.get("content")),
                        "published_on": clean(ref.get("date"))[:10],
                    }
                )
            stats["hits"] = stats.get("hits", 0) + len(results)
            self.failures = 0
            self._rate_limiter_record(success=True)
            elapsed = monotonic() - started
            self._log_info(channel, f"{len(results)} hits", elapsed)
            return results

        headers = {"Authorization": f"Bearer {self.key}"}
        return self._execute_post(channel, payload, headers, started, stats, parse_success)

    def reports(self) -> list[tuple[str, str]]:
        return super().reports()


__all__ = [
    "Search",
    "article_body",
    "find_news",
    "news_queries",
    "read_report",
    "ENDPOINT",
    "QUERIES",
    "LOCAL",
    "NOISE",
    "MIN_PARAGRAPH_LEN",
]
