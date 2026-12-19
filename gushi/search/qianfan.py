"""Qianfan implementation of the shared search-provider protocol."""

from collections import Counter
from typing import Any
from urllib.parse import urlsplit

import requests

from gushi.common.text import clean
from gushi.common.urls import public_url
from gushi.search.base import SITES, BaseSearch, channel_for

ENDPOINT = "https://qianfan.baidubce.com/v2/ai_search/web_search"


class Search(BaseSearch):
    ENDPOINT = ENDPOINT
    PROVIDER_NAME = "Qianfan"
    MODELS = ()
    CONNECT_TIMEOUT = 5
    READ_TIMEOUT = 16
    ERROR_BODY_LIMIT = 400
    INTER_CALL_DELAY = 0

    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.stats: dict[str, Counter] = {}

    def _make_payload(self, model: str, system_prompt: str, query: str, channel: str):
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
        return payload

    def _request_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.key}"}

    def _parse_response(self, response: requests.Response) -> dict[str, Any]:
        data = response.json()
        if (
            not isinstance(data, dict)
            or data.get("error_code")
            or not isinstance(data.get("references", []), list)
        ):
            raise ValueError("Search API error")
        return data

    def _parse_results(self, content: dict[str, Any], channel: str) -> list[dict[str, Any]]:
        results = []
        for ref in content.get("references", []):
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
        return results
