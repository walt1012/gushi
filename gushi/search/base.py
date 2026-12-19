"""Shared base class for LLM-based search fallback providers."""

from __future__ import annotations

import json
import re
from time import monotonic, sleep
from typing import Any
from urllib.parse import urlsplit

import requests

from gushi.common.text import clean
from gushi.common.urls import public_url

# Shared constants for all search providers
MAX_CALLS = 23
MAX_SECONDS = 180
USER_AGENT = "GushiLifeDigest/1.0 (https://github.com/walt1012/gushi)"

CONNECT_TIMEOUT = 5
READ_TIMEOUT = 20

# Site configuration for channel-specific search
SITES = {"wechat": "mp.weixin.qq.com", "douyin": "douyin.com"}


def channel_for(host):
    for name, site in SITES.items():
        if host == site or host.endswith("." + site):
            return name
    return "web"


SEARCH_SYSTEM_PROMPT = (
    "你是一个专注于河南省固始县本地新闻的中文搜索引擎。"
    "用户会给出一个查询词，请返回 JSON 格式的搜索结果数组。"
    "每个结果必须包含 url、title、snippet 三个字段。"
    "url 必须是真实可访问的 HTTPS 链接，不要编造不存在的网址。"
    "title 和 snippet 必须是中文，与固始县相关。"
    "{site_hint}"
    "如果不确定或没有相关结果，返回空数组 []。"
    "输出只包含 JSON，不要包含 Markdown 代码块标记。"
)


class BaseSearch:
    """Base class for an LLM-backed search provider."""

    ENDPOINT: str = ""
    MODELS: tuple[str, ...] = ()
    DEFAULT_MODEL: str = ""
    PROVIDER_NAME: str = ""
    # Override in subclass if different timeout needed
    CONNECT_TIMEOUT: float = CONNECT_TIMEOUT
    READ_TIMEOUT: float = READ_TIMEOUT
    ERROR_BODY_LIMIT: int = 300
    TIMEOUT_FAILURE_THRESHOLD: int = 3
    INTER_CALL_DELAY: float = 0.4

    def __init__(self, key: str) -> None:
        self.key = key
        self.started = monotonic()
        self.calls = 0
        self.failures = 0
        self.stopped = not key
        self.stats: dict[str, dict[str, int]] = {}
        self.session = requests.Session()
        self.model_index = 0

    def _current_model(self) -> str:
        if not self.MODELS:
            return self.DEFAULT_MODEL
        return self.MODELS[self.model_index % len(self.MODELS)]

    def _next_model(self) -> None:
        if self.MODELS:
            self.model_index += 1

    def _site_hint(self, channel: str) -> str:
        if channel in SITES:
            return f" 只返回 {SITES[channel]} 域名下的页面。"
        return ""

    def _make_payload(
        self, model: str, system_prompt: str, query: str, channel: str
    ) -> dict[str, Any]:
        """Subclasses can override to customize request payload."""
        return {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"查询：{query}"},
            ],
        }

    def _request_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.key}",
            "User-Agent": USER_AGENT,
        }

    def _parse_response(self, response: requests.Response) -> str:
        """Extract content from response. Subclasses can override for non-OpenAI APIs."""
        data = response.json()
        return data.get("choices", [{}])[0].get("message", {}).get("content", "{}")

    def _log_error(self, channel: str, error: Exception, elapsed: float, body: str) -> None:
        """Unified error logging. Subclasses can override for extra fields."""
        response = getattr(error, "response", None)
        code = getattr(response, "status_code", None) if response else None
        print(
            f"{self.PROVIDER_NAME} | {channel} | search_failed | "
            f"code={code} | type={type(error).__name__} | elapsed={elapsed:.1f}s | body={body!r}"
        )

    def _log_timeout(self, channel: str, failures: int) -> None:
        """Unified timeout logging."""
        print(f"{self.PROVIDER_NAME} | {channel} | search_timeout | failures={failures}")

    def _parse_results(self, content: Any, channel: str) -> list[dict[str, Any]]:
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            match = re.search(r"\{.*\}", content, re.DOTALL)
            if match:
                try:
                    parsed = json.loads(match.group(0))
                except json.JSONDecodeError:
                    parsed = {}
            else:
                parsed = {}

        if isinstance(parsed, list):
            items = parsed
        elif isinstance(parsed, dict):
            items = parsed.get("results", parsed.get("items", []))
        else:
            items = []

        results: list[dict[str, Any]] = []
        if isinstance(items, list):
            for item in items:
                if not isinstance(item, dict):
                    continue
                url = public_url(item.get("url", ""))
                if not url:
                    continue
                host = urlsplit(url).hostname
                results.append(
                    {
                        "url": url,
                        "host": host,
                        "source": clean(item.get("source")) or host,
                        "title": clean(item.get("title"))[:140],
                        "text": clean(item.get("snippet"))[:500],
                        "published_on": clean(item.get("published_on"))[:10],
                    }
                )
        return results

    def query(self, channel: str, query: str) -> list[dict[str, Any]]:
        stats = self.stats.setdefault(channel, {"calls": 0, "hits": 0, "errors": 0})
        if self.stopped or self.calls >= MAX_CALLS or monotonic() - self.started >= MAX_SECONDS:
            return []
        self.calls += 1
        stats["calls"] += 1
        if self.calls > 1 and self.INTER_CALL_DELAY:
            sleep(self.INTER_CALL_DELAY)

        site_hint = self._site_hint(channel)
        system_prompt = SEARCH_SYSTEM_PROMPT.format(site_hint=site_hint)
        model = self._current_model()
        payload = self._make_payload(model, system_prompt, query, channel)
        started = monotonic()

        try:
            response = self.session.post(
                self.ENDPOINT,
                json=payload,
                headers=self._request_headers(),
                allow_redirects=False,
                timeout=(self.CONNECT_TIMEOUT, self.READ_TIMEOUT),
            )
            if response.status_code in (401, 403, 429):
                self.stopped = True
            response.raise_for_status()
            content = self._parse_response(response)
            results = self._parse_results(content, channel)
            stats["hits"] += len(results)
            self.failures = 0
            return results
        except requests.Timeout:
            self.failures += 1
            stats["errors"] = stats.get("errors", 0) + 1
            self.stopped |= self.failures >= self.TIMEOUT_FAILURE_THRESHOLD
            self._log_timeout(channel, self.failures)
            self._next_model()
            return []
        except (
            requests.RequestException,
            AttributeError,
            TypeError,
            ValueError,
            KeyError,
            IndexError,
        ) as error:
            self.failures += 1
            stats["errors"] = stats.get("errors", 0) + 1
            self.stopped |= self.failures >= 3
            elapsed = monotonic() - started
            response = getattr(error, "response", None)
            body = ""
            if response is not None:
                try:
                    body = response.text[: self.ERROR_BODY_LIMIT]
                except (AttributeError, TypeError, requests.RequestException, UnicodeError):
                    body = "<unreadable>"
            self._log_error(channel, error, elapsed, body)
            self._next_model()
            return []

    def reports(self) -> list[tuple[str, str]]:
        provider = self.PROVIDER_NAME or self.__class__.__name__
        return [
            (
                f"{provider} {k}",
                f"{v.get('calls', 0)} queries · {v.get('hits', 0)} hits · {v.get('errors', 0)} errors",
            )
            for k, v in self.stats.items()
        ]
