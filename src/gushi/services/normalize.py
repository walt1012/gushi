"""Normalize raw leads into structured records using Cloudflare LLM + Kilo fallback.

Takes raw leads from any source (LLM search API or fixed HTTP source) and
asks Cloudflare (with Kilo fallback) to return a clean, structured JSON array.
This keeps the pipeline free of hand-coded field normalization logic.
"""

import json
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from gushi.infra.config import (
    NORMALIZE_MAX_TOTAL_SECONDS,
    WECHAT_GENERIC_SOURCES,
)
from gushi.infra.providers import CloudflareProvider, KiloProvider
from gushi.infra.utils import canonical_url, channel_for, clean, site_name
from gushi.infra.utils.env import get_env
from gushi.services.fetch import article_page

ENRICHED_TEXT_LIMIT = 2200

NORMALIZE_PROMPT = """你是一个新闻线索整理助手。用户会给你一些原始的新闻线索（可能包含标题、完整正文、片段、来源、发布时间、域名等，但格式不统一，有些字段可能缺失）。

上游搜索阶段的目标是尽量完整地捕捉信息；你的职责是理解这些信息，把它标准化为下游统一字段，并在有依据时补全缺失字段：
- url: 规范化的唯一原文链接
- title: 简洁准确的中文标题
- text: 保留完整正文或充分的内容摘要，不要缩写原文
- published_on: 发布日期 YYYY-MM-DD；根据正文、标题或来源信息推断，无法确定才留空
- source: 发布网站、媒体或公众号名称；根据域名、正文或页面信息补全
- feed: 来源栏目/频道
- detail: 原文读取状态，article_read 或 search_snippet
- channel: 渠道，web / wechat / douyin；根据域名和来源判断
- host: 链接域名

要求：不要编造不存在的事实；不要丢弃线索，只有完全无法整理的才跳过。只输出JSON数组，不要Markdown代码块。

请整理以下线索：
{leads_json}"""


def _needs_completion(lead: dict) -> bool:
    return bool(
        not lead.get("published_on") or not lead.get("source")
    )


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


def _enrich_lead(lead: dict, body: str) -> dict:
    """Return a copy of ``lead`` enriched with an article body when available."""
    metadata: dict = {}
    if not body:
        body, metadata = article_page(lead.get("url") or "")
    enriched = dict(lead)
    if body and len(body) > len(enriched.get("text", "")):
        enriched["text"] = body[:ENRICHED_TEXT_LIMIT]
        enriched["detail"] = "article_read"
    if not enriched.get("published_on") and metadata.get("published_on"):
        enriched["published_on"] = metadata["published_on"]
    if not enriched.get("source"):
        source = metadata.get("account") or metadata.get("site")
        if source:
            enriched["source"] = source
    return enriched


def _prepare_leads(leads: list[dict]) -> list[dict]:
    """Read articles for incomplete leads so a single LLM pass can fill them."""

    def prepare(lead: dict) -> dict:
        body = lead.get("_body", "")
        clean_lead = {key: value for key, value in lead.items() if key != "_body"}
        if body or _needs_completion(clean_lead):
            return _enrich_lead(clean_lead, body)
        return clean_lead

    with ThreadPoolExecutor(max_workers=6) as pool:
        return list(pool.map(prepare, leads))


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
    return merged


def normalize_leads(leads: list[dict]) -> tuple[list[dict], str, str]:
    """Batch-normalize raw leads using Cloudflare LLM, with Kilo fallback.

    Tries Cloudflare first; if it fails or returns nothing, tries Kilo.
    Returns the normalized results merged with any original leads that the
    model omitted, the provider that succeeded, and any earlier provider
    failure reason when a fallback occurred.
    """
    if not leads:
        raise RuntimeError("No leads to normalize")

    prepared = _prepare_leads(leads)
    return _normalize_batch(prepared)
