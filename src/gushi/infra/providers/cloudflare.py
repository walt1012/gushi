"""Cloudflare Workers AI provider via OpenAI-compatible chat completions endpoint."""

import json
import re
from datetime import datetime
from time import monotonic
from typing import Any
from urllib.parse import urlsplit

from gushi.infra.config import CHINA, SITES
from gushi.infra.providers.base import (  # noqa: F401
    MAX_CALLS,
    MAX_SECONDS,
    BaseSearch,
    clean,
    public_url,
)
from gushi.infra.utils import channel_for

ENDPOINT_TEMPLATE = (
    "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1"
)


class Search(BaseSearch):
    """Cloudflare Workers AI provider using OpenAI-compatible chat completions."""

    PROVIDER_NAME = "Cloudflare"
    MODELS = ("@cf/meta/llama-3.1-8b-instruct",)
    CONNECT_TIMEOUT = 5

    def __init__(self, key: str, account_id: str | None = None) -> None:
        super().__init__(key)
        self.account_id = account_id or ""
        self.ENDPOINT = ENDPOINT_TEMPLATE.format(account_id=self.account_id)
        self.stats: dict[str, Any] = {}

    def query(self, channel: str, query: str) -> list[dict[str, Any]]:
        stats = self.stats.setdefault(channel, {"calls": 0, "hits": 0, "errors": 0})
        if not self._rate_limit_check(channel, stats):
            return []

        today = datetime.now(CHINA).date().isoformat()
        site_hint = (
            f" 只返回 {SITES[channel]} 域名下的页面。"
            if channel in SITES
            else ""
        )
        system_prompt = (
            "你是一个专注于河南省固始县本地新闻的中文搜索引擎。"
            f"当前日期是 {today}。"
            "用户会给出一个查询词，请返回 JSON 格式的搜索结果数组。"
            "每个结果必须包含 url、title、snippet 三个字段。"
            "url 必须是真实可访问的 HTTPS 链接，不要编造不存在的网址。"
            "title 和 snippet 必须是中文，与固始县相关。"
            f"{site_hint}"
            "如果不确定或没有相关结果，返回空数组 []。"
            "输出只包含 JSON，不要包含 Markdown 代码块标记。"
        )
        payload = {
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"查询：{query}"},
            ],
        }

        started = monotonic()

        def parse_success(
            response, channel: str, started: float, stats: dict
        ) -> list[dict[str, Any]]:
            data = response.json()
            result = data.get("result", {})
            content = result.get("response", "{}") if isinstance(result, dict) else "{}"
            try:
                parsed = json.loads(content)
            except json.JSONDecodeError:
                match = re.search(r"\{.*\}", content, re.DOTALL)
                parsed = json.loads(match.group(0)) if match else {}
            if isinstance(parsed, list):
                items = parsed
            elif isinstance(parsed, dict):
                items = parsed.get("results", parsed.get("items", []))
            else:
                items = []
            results = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                url = public_url(item.get("url", ""))
                if not url:
                    continue
                host = urlsplit(url).hostname
                if channel in SITES and channel_for(host) != channel:
                    continue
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
            stats["hits"] = stats.get("hits", 0) + len(results)
            self.failures = 0
            self._rate_limiter_record(success=True)
            elapsed = monotonic() - started
            self._log_info(channel, f"{len(results)} hits", elapsed)
            return results

        headers = {"Authorization": f"Bearer {self.key}"}
        return self._execute_post(channel, payload, headers, started, stats, parse_success)


__all__ = [
    "Search",
    "ENDPOINT_TEMPLATE",
]
