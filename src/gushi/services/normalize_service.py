"""Normalize raw leads into structured records using Cloudflare LLM + Kilo fallback.

Takes raw leads from any source (LLM search API or fixed HTTP source) and
asks Cloudflare (with Kilo fallback) to return a clean, structured JSON array.
This keeps the pipeline free of hand-coded field normalization logic.
"""

import json

from gushi.infra.providers import CloudflareSearch, FallbackSearch, KiloSearch
from gushi.infra.utils.env import get_env

NORMALIZE_SYSTEM_PROMPT = """你是一个新闻线索整理助手。用户会给你一些原始的新闻线索（可能包含标题、正文片段、来源、发布时间等，但格式不统一，有些字段可能缺失）。

请将每条线索整理为结构化JSON数组，每项包含以下字段：
- url: 原始链接
- title: 标题（简洁，中文）
- text: 正文摘要（100-300字）
- published_on: 发布日期（YYYY-MM-DD，如果无法确定则留空字符串）
- source: 来源名称
- detail: 线索类型（search_snippet/article_read/listing_summary/submitted_notice）
- channel: 渠道（web/wechat/douyin）
- feed: 信息源名称

只输出JSON数组，不要Markdown代码块。如果某条线索无法整理，跳过它。"""


class NormalizeService:
    """Batch-normalize raw leads using Cloudflare LLM, with Kilo fallback.

    If neither Cloudflare nor Kilo is configured, returns the leads unchanged
    so the pipeline can still proceed without LLM normalization.
    """

    def __init__(self):
        cloudflare_key = get_env("CLOUDFLARE_API_KEY")
        kilo_key = get_env("KILO_API_KEY")
        if not cloudflare_key and not kilo_key:
            self.search = None
            return
        cloudflare = CloudflareSearch(cloudflare_key, get_env("CLOUDFLARE_ACCOUNT_ID"))
        kilo = KiloSearch(kilo_key) if kilo_key else None
        self.search = FallbackSearch(cloudflare, kilo, fallback_on_empty=True)

    def normalize(self, leads: list[dict]) -> list[dict]:
        if not leads or self.search is None:
            return leads
        prompt = (
            "请将以下原始新闻线索整理为结构化JSON数组：\n"
            + json.dumps(leads, ensure_ascii=False, indent=2)
        )
        try:
            return self.search.query("web", prompt, system_prompt=NORMALIZE_SYSTEM_PROMPT)
        except Exception:
            return leads
