"""Normalize raw leads into structured records using Cloudflare LLM + Kilo fallback.

Takes raw leads from any source (LLM search API or fixed HTTP source) and
asks Cloudflare (with Kilo fallback) to return a clean, structured JSON array.
This keeps the pipeline free of hand-coded field normalization logic.
"""

import json
from urllib.parse import urlsplit

from gushi.infra.config import (
    NORMALIZE_MAX_TOTAL_SECONDS,
    WECHAT_GENERIC_SOURCES,
)
from gushi.infra.providers import CloudflareProvider, KiloProvider
from gushi.infra.utils import canonical_url, channel_for, clean, site_name
from gushi.infra.utils.env import get_env

REQUIRED_FIELDS = ("url", "title", "text", "published_on", "source")

NORMALIZE_PROMPT = """你是一个新闻线索整理助手。用户会给你一些原始的新闻线索（可能包含标题、正文或摘要、来源、发布时间、域名等，但格式不统一，有些字段可能缺失）。

请在一次回复中完成全部归一化与补全工作：
- url: 规范化的唯一原文链接（必填）
- title: 简洁准确的中文标题（必填）
- text: 保留或充分的内容摘要，不要缩写原文（必填）
- published_on: 发布日期 YYYY-MM-DD；根据正文、标题或来源信息推断，无法确定才留空（必填）
- source: 发布网站、媒体或公众号名称；根据域名、正文或页面信息补全（必填）
- feed: 来源栏目/频道
- detail: 原文读取状态，article_read 或 search_snippet
- channel: 渠道，web / wechat / douyin；根据域名和来源判断
- host: 链接域名

要求：
- 不要编造不存在的事实。
- 必填字段（url、title、text、published_on、source）无法补全的线索不要输出。
- 只输出JSON数组，不要Markdown代码块。

请整理以下线索：
{leads_json}"""


def _complete(lead: dict) -> bool:
    return all(str(lead.get(field) or "").strip() for field in REQUIRED_FIELDS)


def _build_providers() -> list[tuple[str, object]]:
    return [
        (
            "Cloudflare",
            CloudflareProvider(
                get_env("CLOUDFLARE_API_KEY"),
                get_env("CLOUDFLARE_ACCOUNT_ID"),
                max_total=NORMALIZE_MAX_TOTAL_SECONDS,
            ),
        ),
        ("Kilo", KiloProvider(get_env("KILO_API_KEY"), max_total=NORMALIZE_MAX_TOTAL_SECONDS)),
    ]


def _normalize_batch(leads: list[dict]) -> tuple[list[dict], str, str]:
    prompt = NORMALIZE_PROMPT.format(leads_json=json.dumps(leads, ensure_ascii=False, indent=2))
    failures: list[str] = []
    for name, provider in _build_providers():
        results = _normalize_with(provider, prompt)
        if results:
            return _merge_results(results, leads), name, " | ".join(failures)
        failures.append(f"{name}: {provider.last_error or 'no usable leads'}")
    raise RuntimeError("Lead normalization failed: " + " | ".join(failures))


def _normalize_with(provider, prompt: str) -> list[dict]:
    try:
        return provider.query("web", prompt)
    finally:
        provider.session.close()


def _merge_results(results: list[dict], leads: list[dict]) -> list[dict]:
    """Restore original lead fields the model lost or shortened."""
    originals: dict[str, dict] = {}
    for lead in leads:
        url = lead.get("url")
        if url:
            originals.setdefault(canonical_url(url), lead)
    merged: list[dict] = []
    seen: set[str] = set()
    for row in results:
        if not isinstance(row, dict) or not row.get("url"):
            continue
        key = canonical_url(row["url"])
        if key in seen:
            continue
        original = originals.get(key)
        if not original:
            # Drop model-invented URLs that were not present in the input leads.
            continue
        seen.add(key)
        for field in ("channel", "host", "feed", "source", "detail", "published_on"):
            if not row.get(field) and original.get(field):
                row[field] = original[field]
        if len(original.get("text", "")) > len(row.get("text", "")):
            row["text"] = original["text"]
        if not row.get("title"):
            row["title"] = original.get("title", "")
        host = row.get("host") or (urlsplit(row["url"]).hostname or "")
        row["host"] = host
        row["channel"] = row.get("channel") or channel_for(host)
        source = clean(row.get("source"))
        if source == host or source in WECHAT_GENERIC_SOURCES:
            source = ""
        mapped = site_name(host)
        if row["channel"] == "wechat":
            row["source"] = source
        else:
            source = source or mapped
            if mapped != host and source.startswith(mapped):
                source = mapped
            row["source"] = source or mapped
        row["feed"] = row.get("feed") or f"搜索 {row['channel']}"
        row["detail"] = row.get("detail") or "search_snippet"
        merged.append(row)
    for key, original in originals.items():
        if key not in seen:
            seen.add(key)
            merged.append(original)
    return [row for row in merged if _complete(row)]


def normalize_leads(leads: list[dict]) -> tuple[list[dict], str, str]:
    """Batch-normalize raw leads using Cloudflare LLM, with Kilo fallback.

    Tries Cloudflare first; if it fails or returns nothing, tries Kilo.
    Incomplete leads (missing any required field after normalization) are
    dropped so they never enter the next pipeline stage.
    """
    if not leads:
        raise RuntimeError("No leads to normalize")

    return _normalize_batch(leads)
