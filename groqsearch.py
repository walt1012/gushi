"""Groq search fallback for Qianfan.

Groq is an LLM inference API. This module uses its /chat/completions endpoint
to generate search-result-like JSON when Qianfan is unavailable or empty.
"""

from typing import Any
from search_base import BaseSearch, CONNECT_TIMEOUT, READ_TIMEOUT

ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"

GROQ_MODELS = (
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
)


class GroqSearch(BaseSearch):
    ENDPOINT = ENDPOINT
    MODELS = GROQ_MODELS
    PROVIDER_NAME = "Groq"

    # Override with stricter settings for GitHub Actions hang prevention
    def query(self, channel: str, query: str) -> list[dict[str, Any]]:
        # Groq in Actions often hangs silently - use shorter timeout and fail fast
        from search_base import MAX_CALLS, MAX_SECONDS, USER_AGENT, monotonic, sleep
        from qianfan import SITES
        import requests

        stats = self.stats.setdefault(channel, {"calls": 0, "hits": 0, "errors": 0})
        if self.stopped or self.calls >= MAX_CALLS or monotonic() - self.started >= MAX_SECONDS:
            return []
        self.calls += 1
        stats["calls"] += 1
        if self.calls > 1:
            sleep(0.4)

        site_hint = ""
        if channel in SITES:
            site_hint = f" 只返回 {SITES[channel]} 域名下的页面。"

        system_prompt = (
            "你是一个专注于河南省固始县本地新闻的中文搜索引擎。"
            "用户会给出一个查询词，请返回 JSON 格式的搜索结果数组。"
            "每个结果必须包含 url、title、snippet 三个字段。"
            "url 必须是真实可访问的 HTTPS 链接，不要编造不存在的网址。"
            "title 和 snippet 必须是中文，与固始县相关。"
            f"{site_hint}"
            "如果不确定或没有相关结果，返回空数组 []。"
            "输出只包含 JSON，不要包含 Markdown 代码块标记。"
        )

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
                timeout=(CONNECT_TIMEOUT, 15),  # Shorter read timeout for Groq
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
        except requests.Timeout:
            # Timeout is a strong signal of network issues - fail fast
            self.failures += 1
            stats["errors"] = stats.get("errors", 0) + 1
            self.stopped |= self.failures >= 3  # Stop after 3 timeouts (match other errors)
            print(f"Groq {channel} search timeout (failures={self.failures})")
            self._next_model()
            return []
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
                f"Groq {channel} search failed "
                f"(code={code}, type={type(error).__name__}). body={body!r}"
            )
            self._next_model()
            return []