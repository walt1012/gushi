"""Mixin for LLM chat providers that support merged multi-intent search queries.

Provides ``query_merged()`` and ``_parse_merged_results()`` so that multiple
failed search intents can be sent to a single chat-completion request,
saving free-tier API quota.

Note: This uses an LLM chat completion endpoint (not a dedicated search API).
The model generates search-result-like JSON based on its own knowledge;
returned URLs are validated before being used, but may still be invalid
or unreachable.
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
from gushi.infra.providers.base import USER_AGENT, clean, public_url
from gushi.infra.utils import ActivityTimeout, post_with_activity


class MergedSearchMixin:
    """Shared implementation for merged multi-intent search via chat API."""

    # Subclasses must define:
    #   MERGED_SEARCH_SYSTEM_PROMPT: str

    def query_merged(self, queries: list[tuple[str, str]]) -> list[dict[str, Any]]:
        """Batch multiple failed queries into one chat completion request."""
        if not queries or self.stopped:
            return []

        self._rate_limiter_acquire()

        stats = self.stats.setdefault("merged", {"calls": 0, "hits": 0, "errors": 0})
        self.calls += 1
        stats["calls"] += 1

        lines = ["请同时搜索以下固始县新闻方面，每个方面返回 2-3 条结果："]
        for channel, q in queries:
            lines.append(f"- {q}")
        merged_query = "\n".join(lines)

        payload = {
            "model": self._current_model(),
            "messages": [
                {"role": "system", "content": self.MERGED_SEARCH_SYSTEM_PROMPT},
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
                max_total=MERGED_SEARCH_TOTAL_SECONDS,
                idle_timeout=MERGED_SEARCH_IDLE_TIMEOUT_SECONDS,
                connect_timeout=MERGED_SEARCH_CONNECT_TIMEOUT,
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
                stats["errors"] += 1
                return []
            if status_code in (401, 403):
                self.stopped = True
            # Kilo 网关在代理层自动注入 function calling，无法通过 tool_choice 禁用。
            # 若返回 400 且体中包含 DEGRADED，说明网关注入的函数已降级，标记 stopped
            # 避免后续 merged 请求重复失败。
            if status_code == 400:
                try:
                    body_text = response.text
                except Exception:
                    body_text = ""
                if "DEGRADED" in body_text or "degraded" in body_text.lower():
                    self.failures += 1
                    stats["errors"] += 1
                    elapsed = monotonic() - started
                    self._log_error(
                        "merged",
                        Exception(f"HTTP {status_code} DEGRADED function"),
                        elapsed,
                        body_text[:300],
                    )
                    return []
            response.raise_for_status()
            content = self._parse_response(response)
            results = self._parse_merged_results(content, queries)
            stats["hits"] += len(results)
            self.failures = 0
            self._rate_limiter_record(success=True)
            elapsed = monotonic() - started
            self._log_info("merged", f"{len(results)} hits", elapsed)
            self._log_debug_merged(content, queries, results)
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

    def _log_debug_merged(
        self,
        content: str,
        queries: list[tuple[str, str]],
        results: list[dict[str, Any]],
    ) -> None:
        """Debug log for merged search parsing: show raw content and filtered count."""
        import logging

        logger = logging.getLogger(f"gushi.{self.PROVIDER_NAME or self.__class__.__name__}")
        try:
            parsed = __import__("json").loads(content)
        except Exception:
            parsed = None
        total_items = len(parsed) if isinstance(parsed, list) else 0
        valid_items = len(results)
        logger.debug(
            "%s | merged | debug | total_items=%d | valid_items=%d | queries=%d",
            self.PROVIDER_NAME or self.__class__.__name__,
            total_items,
            valid_items,
            len(queries),
        )
        if total_items != valid_items and logger.isEnabledFor(logging.DEBUG):
            logger.debug(
                "%s | merged | debug | raw_content=%r",
                self.PROVIDER_NAME or self.__class__.__name__,
                content[:500],
            )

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
