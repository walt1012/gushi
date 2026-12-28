"""Business service for merged multi-intent search via chat API.

Batches multiple failed search intents into a single LLM chat-completion
request, saving free-tier API quota.  This is business logic (batching
strategy, prompt selection, result parsing), not provider infrastructure.

The provider passed in must expose: ``session``, ``ENDPOINT``, ``key``,
``_rate_limiter``, ``_rate_limiter_acquire()``, ``_rate_limiter_record()``.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

import requests

from gushi.infra.config import CHINA, CONNECT_TIMEOUT, MERGED_SEARCH_TOTAL_SECONDS
from gushi.infra.providers.base import (
    USER_AGENT,
    check_response_status,
    clean,
    public_url,
)
from gushi.infra.utils import RequestTimeout, post_with_timeout

# Business prompt for merged multi-intent search.
MERGED_SEARCH_PROMPT = """你是一个专注于河南省固始县本地新闻的中文搜索引擎。
用户会给出多个查询方面，请每个方面返回 2-3 条搜索结果。
每个结果必须包含 url、title、snippet、published_on、source、category 字段。
published_on 是文章发布日期，格式为 YYYY-MM-DD；无法确定时请根据搜索上下文估算最近日期。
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
        A provider instance (KiloProvider, OpenRouterProvider, ...) that
        exposes the HTTP client attributes listed above.
    system_prompt:
        The business prompt to use for merged search, supplied by the caller.
    """

    def __init__(self, provider: Any, system_prompt: str) -> None:
        self.provider = provider
        self.system_prompt = system_prompt
        self.calls = 0
        self.failures = 0
        self.stats: dict[str, dict[str, int]] = {}

    def query_merged(self, queries: list[tuple[str, str]]) -> list[dict[str, Any]]:
        """Batch multiple failed queries into one chat completion request."""
        if not queries or self.provider.stopped:
            return []

        self.provider.last_error = ""
        self.provider._rate_limiter_acquire()

        stats = self.provider.stats.setdefault("merged", {"calls": 0, "hits": 0, "errors": 0})
        self.stats["merged"] = stats
        self.calls += 1
        stats["calls"] += 1

        lines = ["请同时搜索以下固始县新闻方面，每个方面返回 2-3 条结果："]
        for channel, q in queries:
            lines.append(f"- {q}")
        merged_query = "\n".join(lines)

        payload = {
            "model": self.provider.MODEL,
            "messages": [
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": merged_query},
            ],
        }

        total_attempts = getattr(self.provider, "MAX_RETRIES", 0) + 1
        for attempt in range(total_attempts):
            status_code = 0
            try:
                response = post_with_timeout(
                    self.provider.session,
                    self.provider.ENDPOINT,
                    json=payload,
                    headers={
                        "Authorization": f"Bearer {self.provider.key}",
                        "User-Agent": USER_AGENT,
                    },
                    allow_redirects=False,
                    max_total=MERGED_SEARCH_TOTAL_SECONDS,
                    connect_timeout=CONNECT_TIMEOUT,
                )
                status_code = getattr(response, "status_code", 0)
                should_continue, error = check_response_status(
                    response, self.provider._rate_limiter_record
                )
                if not should_continue:
                    self.provider.failures += 1
                    self.failures += 1
                    stats["errors"] += 1
                    self.provider.last_error = error or f"HTTP {status_code}"
                    if attempt < total_attempts - 1:
                        self.provider._rate_limiter_acquire()
                        continue
                    if status_code == 429 or status_code in (401, 403):
                        self.provider.stopped = True
                    return []
                response.raise_for_status()
                content = self.provider._parse_response(response)
                results = self._parse_merged_results(content, queries)
                stats["hits"] += len(results)
                self.provider.failures = 0
                self.failures = 0
                self.provider.last_error = "" if results else "merged search returned no results"
                return results
            except RequestTimeout:
                self.provider.failures += 1
                self.failures += 1
                stats["errors"] += 1
                self.provider.last_error = "timeout: activity timeout"
                self.provider._rate_limiter_record(success=False)
            except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as error:
                self.provider.failures += 1
                self.failures += 1
                stats["errors"] += 1
                self.provider.last_error = type(error).__name__
                self.provider._rate_limiter_record(success=False)
            if attempt < total_attempts - 1:
                self.provider._rate_limiter_acquire()
                continue
            if status_code == 429:
                self.provider.stopped = True
            self.provider.stopped |= (
                self.provider.failures >= self.provider.TIMEOUT_FAILURE_THRESHOLD
            )
            return []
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
        if not isinstance(content, str) or not content.strip():
            return []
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
                if category and q and (q in category or category in q):
                    channel = c
                    break

            published_on = clean(item.get("published_on"))[:10]
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", published_on):
                published_on = str(datetime.now(CHINA).date())
            results.append(
                {
                    "url": url,
                    "host": host,
                    "source": clean(item.get("source")) or host,
                    "title": clean(item.get("title"))[:140],
                    "text": clean(item.get("snippet"))[:500],
                    "published_on": published_on,
                    "channel": channel,
                }
            )

        return results
