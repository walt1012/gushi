"""Qianfan web search provider using the official AI Search API."""

import json
from pathlib import Path
from time import monotonic
from typing import Any
from urllib.parse import urlsplit

import requests

from gushi.config import LOCAL_PATTERN as LOCAL
from gushi.config import NOISE_PATTERN as NOISE
from gushi.config import SITES
from gushi.search.base import (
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
    ActivityTimeout,
    channel_for,
    grams,  # noqa: F401
    post_with_activity,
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
        # Enforce per-endpoint RPM quota before issuing any request.
        self._rate_limiter_acquire()
        stats = self.stats.setdefault(channel, {})
        if self.stopped or self.calls >= MAX_CALLS or monotonic() - self.started >= MAX_SECONDS:
            return []
        self.calls += 1
        stats["calls"] = stats.get("calls", 0) + 1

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
        try:
            response = post_with_activity(
                self.session,
                self.ENDPOINT,
                json=payload,
                headers={"Authorization": f"Bearer {self.key}"},
                allow_redirects=False,
                max_total=120.0,
                idle_timeout=10.0,
                connect_timeout=self.CONNECT_TIMEOUT,
            )
            status_code = getattr(response, "status_code", 0)
            try:
                status_code = int(status_code)
            except (TypeError, ValueError):
                status_code = 0
            if status_code == 429:
                retry_after = response.headers.get("Retry-After", "")
                self._rate_limiter_record(success=False, retry_after=retry_after)
                self.stopped = True
                self.failures += 1
                stats["errors"] = stats.get("errors", 0) + 1
                elapsed = monotonic() - started
                self._log_error(
                    channel, Exception("429 rate limited"), elapsed, response.text[:200]
                )
                return []
            if status_code in (401, 403):
                self.stopped = True
            response.raise_for_status()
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
        except ActivityTimeout:
            self.failures += 1
            stats["errors"] = stats.get("errors", 0) + 1
            self.stopped |= self.failures >= self.TIMEOUT_FAILURE_THRESHOLD
            elapsed = monotonic() - started
            self._log_timeout(channel, self.failures)
            self._rate_limiter_record(success=False)
            return []
        except requests.Timeout:
            self.failures += 1
            stats["errors"] = stats.get("errors", 0) + 1
            self.stopped |= self.failures >= self.TIMEOUT_FAILURE_THRESHOLD
            elapsed = monotonic() - started
            self._log_timeout(channel, self.failures)
            self._rate_limiter_record(success=False)
            return []
        except (requests.RequestException, ValueError) as error:
            self.failures += 1
            stats["errors"] = stats.get("errors", 0) + 1
            self.stopped |= self.failures >= self.TIMEOUT_FAILURE_THRESHOLD
            elapsed = monotonic() - started
            response = getattr(error, "response", None)
            body = ""
            if response is not None:
                try:
                    body = response.text[:400]
                except Exception:
                    body = "<unreadable>"
            self._log_error(channel, error, elapsed, body)
            self._rate_limiter_record(success=False)
            return []

    def reports(self) -> list[tuple[str, str]]:
        return [
            (
                f"{self.PROVIDER_NAME} {k}",
                f"{c.get('calls', 0)} queries · {c.get('hits', 0)} hits · {c.get('errors', 0)} errors",
            )
            for k, c in self.stats.items()
        ]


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
