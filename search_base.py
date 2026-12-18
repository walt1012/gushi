"""Shared base class for LLM-based search fallback providers."""

from __future__ import annotations

import json
import re
from time import monotonic, sleep
from typing import Any
from urllib.parse import urlsplit

import requests

# Shared constants for all search providers
MAX_CALLS = 23
MAX_SECONDS = 180
USER_AGENT = "GushiLifeDigest/1.0 (https://github.com/walt1012/gushi)"

# Stricter timeouts for GitHub Actions environment
CONNECT_TIMEOUT = 5
READ_TIMEOUT = 20  # Reduced from 16 to 20 to allow slightly more time but fail faster on hang

# Site configuration for channel-specific search
SITES = {"wechat": "mp.weixin.qq.com", "douyin": "douyin.com"}

# Shared utility functions
def clean(value):
    return " ".join(value.split()) if isinstance(value, str) else ""

def public_url(raw):
    """Accept only HTTPS web links with ordinary DNS names and no credentials."""
    try:
        url = re.sub(r"^http://", "https://", clean(raw)).split("#", 1)[0]
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or parsed.netloc.lower() != parsed.hostname
            or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", parsed.hostname or "")
            or re.search(r'[\s<>\"\\]', url)
        ):
            return ""
        return url
    except ValueError:
        return ""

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
        self.model_index += 1

    def _site_hint(self, channel: str) -> str:
        if channel in SITES:
            return f" 只返回 {SITES[channel]} 域名下的页面。"
        return ""

    def _parse_results(self, content: str) -> list[dict[str, Any]]:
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
        if self.calls > 1:
            sleep(0.4)

        site_hint = self._site_hint(channel)
        system_prompt = SEARCH_SYSTEM_PROMPT.format(site_hint=site_hint)
        model = self._current_model()

        try:
            response = self.session.post(
                self.ENDPOINT,
                json={
                    "model": model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": f"查询：{query}"},
                    ],
                },
                headers={
                    "Authorization": f"Bearer {self.key}",
                    "User-Agent": USER_AGENT,
                },
                allow_redirects=False,
                timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
            )
            if response.status_code in (401, 403, 429):
                self.stopped = True
            response.raise_for_status()
            data = response.json()
            content = data.get("choices", [{}])[0].get("message", {}).get("content", "{}")
            results = self._parse_results(content)
            stats["hits"] += len(results)
            self.failures = 0
            return results
        except (requests.RequestException, ValueError, KeyError, IndexError) as error:
            self.failures += 1
            stats["errors"] = stats.get("errors", 0) + 1
            self.stopped |= self.failures >= 3
            response = getattr(error, "response", None)
            code = getattr(response, "status_code", None) if response else None
            body = ""
            if response is not None:
                try:
                    body = response.text[:300]
                except Exception:
                    body = "<unreadable>"
            print(
                f"{self.__class__.__name__} {channel} search failed "
                f"(code={code}, type={type(error).__name__}). body={body!r}"
            )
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