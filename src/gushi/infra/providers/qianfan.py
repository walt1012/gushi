"""Qianfan web search provider using the official AI Search API."""

from time import monotonic
from typing import Any
from urllib.parse import urlsplit

from gushi.infra.config import SITES
from gushi.infra.providers.base import BaseProvider, clean, public_url
from gushi.infra.utils import channel_for

QIANFAN_ENDPOINT = "https://qianfan.baidubce.com/v2/ai_search/web_search"
QIANFAN_RATE_LIMIT = {"max_rpm": 12, "min_interval": 5.0}


class QianfanProvider(BaseProvider):
    """Qianfan web search provider using the official AI Search API."""

    ENDPOINT = QIANFAN_ENDPOINT
    RATE_LIMIT = QIANFAN_RATE_LIMIT
    PROVIDER_NAME = "Qianfan"
    MODELS = ()
    CONNECT_TIMEOUT = 5

    def query(
        self, channel: str, query: str, system_prompt: str | None = None
    ) -> list[dict[str, Any]]:
        stats = self.stats.setdefault(channel, {"calls": 0, "hits": 0, "errors": 0})
        if not self._rate_limit_check(channel, stats):
            return []

        messages = [{"role": "user", "content": query}]
        if system_prompt:
            messages.insert(0, {"role": "system", "content": system_prompt})
        payload = {
            "messages": messages,
            "search_source": "baidu_search_v2",
            "edition": "standard",
            "resource_type_filter": [{"type": "web", "top_k": 20}],
        }
        if channel != "history":
            payload["search_recency_filter"] = "week"
        if channel in SITES:
            payload["search_filter"] = {"match": {"site": [SITES[channel]]}}

        started = monotonic()

        def parse_success(
            response, channel: str, started: float, stats: dict
        ) -> list[dict[str, Any]]:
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
            return results

        headers = {"Authorization": f"Bearer {self.key}"}
        return self._execute_post(channel, payload, headers, started, stats, parse_success)


__all__ = [
    "QianfanProvider",
    "QIANFAN_ENDPOINT",
    "QIANFAN_RATE_LIMIT",
]
