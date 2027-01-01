"""Qianfan web search provider using the official AI Search API."""

from typing import Any
from urllib.parse import urlsplit

from gushi.infra.config import SITES
from gushi.infra.providers.base import BaseProvider
from gushi.infra.providers.registry import QIANFAN_ENDPOINT
from gushi.infra.utils import channel_for, clean, public_url


class QianfanProvider(BaseProvider):
    """Qianfan web search provider using the official AI Search API."""

    ENDPOINT = QIANFAN_ENDPOINT
    MODEL = ""
    PROVIDER_NAME = "Qianfan"

    def build_query_payload(
        self, channel: str, query: str, system_prompt: str | None
    ) -> dict[str, Any]:
        messages = [{"role": "user", "content": query}]
        if system_prompt:
            messages.insert(0, {"role": "system", "content": system_prompt})
        payload: dict[str, Any] = {
            "messages": messages,
            "search_source": "baidu_search_v2",
            "edition": "standard",
            "resource_type_filter": [{"type": "web", "top_k": 20}],
        }
        if channel != "history":
            payload["search_recency_filter"] = "week"
        if channel in SITES:
            payload["search_filter"] = {"match": {"site": [SITES[channel]]}}
        return payload

    def parse_query_response(self, response, channel: str, stats: dict) -> list[dict[str, Any]]:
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
                    "text": clean(ref.get("snippet"))[:500],
                    "published_on": clean(ref.get("date"))[:10],
                }
            )
        stats["hits"] = stats.get("hits", 0) + len(results)
        self.failures = 0
        self.last_error = ""
        self.error_kind = ""
        self._rate_limiter_record(success=True)
        return results


__all__ = [
    "QianfanProvider",
    "QIANFAN_ENDPOINT",
]
