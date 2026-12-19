"""Kilo search fallback for Qianfan.

Kilo is primarily an LLM chat API. This module uses its /chat/completions
endpoint to generate search-result-like JSON when Qianfan is unavailable or
misconfigured. URLs are validated before being returned.

Unlike Qianfan (a dedicated search API that takes one query per request),
Kilo is a general chat model and can handle multiple query intents in a
single request.  ``query_merged`` batches several failed Qianfan queries into
one LLM call, saving free-tier API quota.
"""

from __future__ import annotations

import json
import re
from time import monotonic
from typing import Any
from urllib.parse import urlsplit

import requests

from gushi.search.base import BaseSearch, USER_AGENT, clean, public_url
from gushi.utils import RateLimiter, post_with_activity, ActivityTimeout

# Kilo AI Gateway (official endpoint per https://kilo.ai/docs/gateway)
ENDPOINT = "https://ai-gateway.kilo.ai/api/v1/chat/completions"

KILO_SEARCH_MODELS = (
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "nvidia/nemotron-3.5-super-vl:free",
    "kilo-auto/free",
)

# System prompt for merged multi-intent search via Kilo chat API.
KILO_MERGED_SEARCH_SYSTEM_PROMPT = (
    "你是一个专注于河南省固始县本地新闻的中文搜索引擎。"
    "用户会给出多个查询方面，请每个方面返回 2-3 条搜索结果。"
    "每个结果必须包含 url、title、snippet、category 四个字段。"
    "url 必须是真实可访问的 HTTPS 链接，不要编造不存在的网址。"
    "title 和 snippet 必须是中文，与固始县相关。"
    "category 是查询所属的方面，如 招聘就业、教育学校、便民活动等。"
    "如果某个方面没有相关结果，该方面返回空数组。"
    "输出只包含 JSON，不要包含 Markdown 代码块标记。"
)


class KiloSearch(BaseSearch):
    ENDPOINT = ENDPOINT
    MODELS = KILO_SEARCH_MODELS
    DEFAULT_MODEL = KILO_SEARCH_MODELS[0]
    PROVIDER_NAME = "Kilo"
    # Merged multi-intent queries need more time for the model to reason
    # across several aspects and produce a larger JSON response.
    READ_TIMEOUT = 300

    def query_merged(self, queries: list[tuple[str, str]]) -> list[dict[str, Any]]:
        """Batch multiple failed Qianfan queries into one Kilo LLM request.

        Parameters
        ----------
        queries:
            List of ``(channel, query)`` tuples that Qianfan returned empty
            for.  All are sent in a single chat completion so Kilo can
            reason across intents and return results for several aspects at
            once.

        Returns
        -------
        list of search-result dicts, same shape as ``BaseSearch._parse_results``.
        """
        if not queries or self.stopped:
            return []

        # Enforce per-endpoint RPM quota before issuing the request.
        self._rate_limiter_acquire()

        stats = self.stats.setdefault("merged", {"calls": 0, "hits": 0, "errors": 0})
        self.calls += 1
        stats["calls"] += 1

        # Build a single prompt listing all pending intents.
        lines = ["请同时搜索以下固始县新闻方面，每个方面返回 2-3 条结果："]
        for channel, q in queries:
            lines.append(f"- {q}")
        merged_query = "\n".join(lines)

        payload = {
            "model": self._current_model(),
            "messages": [
                {"role": "system", "content": KILO_MERGED_SEARCH_SYSTEM_PROMPT},
                {"role": "user", "content": merged_query},
            ],
        }

        started = monotonic()
        try:
            response = post_with_activity(
                self.session,
                self.ENDPOINT,
                json=payload,
                headers={
                    "Authorization": f"Bearer {self.key}",
                    "User-Agent": USER_AGENT,
                },
                allow_redirects=False,
                max_total=300.0,
                idle_timeout=30.0,
                connect_timeout=self.CONNECT_TIMEOUT,
            )
            if response.status_code == 429:
                retry_after = response.headers.get("Retry-After", "")
                self._rate_limiter_record(success=False, retry_after=retry_after)
                self.stopped = True
                self.failures += 1
                stats["errors"] += 1
                return []
            if response.status_code in (401, 403):
                self.stopped = True
            response.raise_for_status()
            content = self._parse_response(response)
            results = self._parse_merged_results(content, queries)
            stats["hits"] += len(results)
            self.failures = 0
            self._rate_limiter_record(success=True)
            return results
        except ActivityTimeout as error:
            self.failures += 1
            stats["errors"] += 1
            self._rate_limiter_record(success=False)
            elapsed = monotonic() - started
            self._log_error("merged", error, elapsed, "")
            return []
        except (requests.RequestException, ValueError, KeyError, IndexError) as error:
            self.failures += 1
            stats["errors"] += 1
            self._rate_limiter_record(success=False)
            elapsed = monotonic() - started
            response = getattr(error, "response", None)
            body = ""
            if response is not None:
                try:
                    body = response.text[:300]
                except Exception:
                    body = "<unreadable>"
            self._log_error("merged", error, elapsed, body)
            return []

    def _parse_merged_results(
        self, content: str, queries: list[tuple[str, str]]
    ) -> list[dict[str, Any]]:
        """Parse Kilo merged-search JSON, validate URLs, and de-duplicate."""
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

            # Best-effort channel inference from the query text.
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
