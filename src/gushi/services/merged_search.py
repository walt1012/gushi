"""Business service for merged multi-intent search via chat API.

Batches multiple failed search intents into a single LLM chat-completion
request, saving free-tier API quota.  This is business logic (batching
strategy, prompt selection, result parsing), not provider infrastructure.

The provider passed in must expose: ``session``, ``ENDPOINT``, ``key``,
``_rate_limiter``, ``_rate_limiter_acquire()``, ``_rate_limiter_record()``,
``_log_info()``, ``_log_error()``.
"""

from __future__ import annotations

import json
import re
from time import monotonic
from typing import Any
from urllib.parse import urlsplit

import requests

from gushi.infra.config import (
    MERGED_SEARCH_CONNECT_TIMEOUT,
    MERGED_SEARCH_IDLE_TIMEOUT_SECONDS,
    MERGED_SEARCH_TOTAL_SECONDS,
)
from gushi.infra.providers.base import USER_AGENT, check_response_status, clean, public_url
from gushi.infra.utils import ActivityTimeout, post_with_activity

# Business prompt for merged multi-intent search.
MERGED_SEARCH_PROMPT = """你是一个专注于河南省固始县本地新闻的中文搜索引擎。
用户会给出多个查询方面，请每个方面返回 2-3 条搜索结果。
每个结果必须包含 url、title、snippet、category 四个字段。
url 必须是真实可访问的 HTTPS 链接，不要编造不存在的网址。
title 和 snippet 必须是中文，与固始县相关。
category 是查询所属的方面，如 招聘就业、教育学校、便民活动等。
如果某个方面没有相关结果，该方面返回空数组。
输出只包含 JSON，不要包含 Markdown 代码块标记。"""


class MergedSearchService:
    """Batch multiple failed search queries into one chat-completion request.

    Parameters
    ----------
    provider:
        A search provider instance (KiloSearch, OpenRouterSearch, ...) that
        exposes the HTTP client attributes listed above.
    system_prompt:
        The business prompt to use for merged search, supplied by the caller.
    """

    def __init__(self, provider: Any, system_prompt: str) -> None:
        self.provider = provider
        self.system_prompt = system_prompt
        self.stopped = provider.stopped
        self.calls = 0
        self.failures = 0
        self.stats: dict[str, dict[str, int]] = {}

    def query_merged(self, queries: list[tuple[str, str]]) -> list[dict[str, Any]]:
        """Batch multiple failed queries into one chat completion request."""
        if not queries or self.stopped:
            return []

        self.provider._rate_limiter_acquire()

        stats = self.stats.setdefault("merged", {"calls": 0, "hits": 0, "errors": 0})
        self.calls += 1
        stats["calls"] += 1

        lines = ["请同时搜索以下固始县新闻方面，每个方面返回 2-3 条结果："]
        for channel, q in queries:
            lines.append(f"- {q}")
        merged_query = "\n".join(lines)

        payload = {
            "model": self.provider._current_model(),
            "messages": [
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": merged_query},
            ],
        }

        started = monotonic()
        try:
            response = post_with_activity(
                self.provider.session,
                self.provider.ENDPOINT,
                json=payload,
                headers={
                    "Authorization": f"Bearer {self.provider.key}",
                    "User-Agent": USER_AGENT,
                },
                allow_redirects=False,
                max_total=MERGED_SEARCH_TOTAL_SECONDS,
                idle_timeout=MERGED_SEARCH_IDLE_TIMEOUT_SECONDS,
                connect_timeout=MERGED_SEARCH_CONNECT_TIMEOUT,
            )
            should_continue, error = check_response_status(
                response, self.provider._rate_limiter_record
            )
            if not should_continue:
                self.stopped = True
                self.failures += 1
                stats["errors"] += 1
                if "429" in (error or ""):
                    pass  # 429 already implies stop
                return []
            response.raise_for_status()
            content = self.provider._parse_response(response)
            results = self._parse_merged_results(content, queries)
            stats["hits"] += len(results)
            self.failures = 0
            elapsed = monotonic() - started
            self.provider._log_info("merged", f"{len(results)} hits", elapsed)
            return results
        except ActivityTimeout as error:
            self.failures += 1
            stats["errors"] += 1
            self.provider._rate_limiter_record(success=False)
            elapsed = monotonic() - started
            self.provider._log_error("merged", error, elapsed, "")
            return []
        except (requests.RequestException, ValueError, KeyError, IndexError) as error:
            self.failures += 1
            stats["errors"] += 1
            self.provider._rate_limiter_record(success=False)
            elapsed = monotonic() - started
            response = getattr(error, "response", None)
            body = ""
            if response is not None:
                try:
                    body = response.text[:300]
                except Exception:
                    body = "<unreadable>"
            self.provider._log_error("merged", error, elapsed, body)
            return []

    def reports(self) -> list[tuple[str, str]]:
        provider_name = self.provider.PROVIDER_NAME or self.provider.__class__.__name__
        return [
            (
                f"{provider_name} merged {k}",
                f"{v.get('calls', 0)} queries · {v.get('hits', 0)} hits · {v.get('errors', 0)} errors",
            )
            for k, v in self.stats.items()
        ]

    def _parse_merged_results(
        self, content: str, queries: list[tuple[str, str]]
    ) -> list[dict[str, Any]]:
        """Parse merged-search JSON, validate URLs, and de-duplicate."""
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            match = re.search(r"\[.*\]", content, re.DOTALL)
            if match:
                try:
                    parsed = json.loads(match.group(0))
                except json.JSONDecodeError:
                    return []
            else:
                return []

        if not isinstance(parsed, list):
            return []

        results: list[dict[str, Any]] = []
        seen_urls: set[str] = set()

        for item in parsed:
            if not isinstance(item, dict):
                continue
            url = public_url(item.get("url", ""))
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)

            host = urlsplit(url).hostname
            category = clean(item.get("category")) or ""

            channel = "web"
            for c, q in queries:
                if q and (q in category or category in q):
                    channel = c
                    break

            results.append(
                {
                    "url": url,
                    "host": host,
                    "source": clean(item.get("source")) or host,
                    "title": clean(item.get("title"))[:140],
                    "text": clean(item.get("snippet"))[:500],
                    "published_on": clean(item.get("published_on"))[:10],
                    "channel": channel,
                }
            )

        return results
