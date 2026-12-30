"""Normalize raw leads into structured records using OpenRouter LLM + Kilo fallback.

Incomplete leads are prefetched from their source page, then the batch is
normalized in a single LLM pass and filtered down to complete records.
"""

import json
from concurrent.futures import ThreadPoolExecutor
from time import monotonic

from gushi.infra.config import NORMALIZE_MAX_TOTAL_SECONDS
from gushi.infra.providers import KiloProvider, OpenRouterProvider
from gushi.infra.utils import canonical_url, normalize_lead_source
from gushi.infra.utils.env import get_env
from gushi.services.fetch import article_page

REQUIRED_FIELDS = ("url", "title", "text", "published_on", "source")
PREFETCH_TEXT_LIMIT = 2000

NORMALIZE_PROMPT = """你是一个新闻线索整理助手。用户会给你一些原始的新闻线索（可能包含标题、正文或摘要、来源、发布时间、域名等，但格式不统一，有些字段可能缺失）。

请在一次回复中完成全部归一化与补全工作：
- url: 规范化的唯一原文链接（必填）
- title: 简洁准确的中文标题（必填）
- text: 保留或充分的内容摘要（必填）
- published_on: 发布日期 YYYY-MM-DD；根据正文、标题或来源信息推断，无法确定才留空（必填）
- source: 发布网站、媒体或公众号名称；根据域名、正文或页面信息补全（必填）
- feed: 来源栏目/频道（必填）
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


def _needs_completion(lead: dict) -> bool:
    return not _complete(lead)


def _enrich_lead(lead: dict) -> dict:
    if not lead.get("url"):
        return dict(lead)
    body, metadata = article_page(lead["url"])
    enriched = dict(lead)
    if body and len(body[:PREFETCH_TEXT_LIMIT]) > len(enriched.get("text") or ""):
        enriched["text"] = body[:PREFETCH_TEXT_LIMIT]
        enriched["detail"] = "article_read"
    if not enriched.get("published_on") and metadata.get("published_on"):
        enriched["published_on"] = metadata["published_on"]
    if not enriched.get("source"):
        source = metadata.get("account") or metadata.get("site")
        if source:
            enriched["source"] = source
    return enriched


def _prepare_leads(leads: list[dict]) -> list[dict]:
    def prepare(lead: dict) -> dict:
        return _enrich_lead(lead) if _needs_completion(lead) else dict(lead)

    with ThreadPoolExecutor(max_workers=6) as pool:
        return list(pool.map(prepare, leads))


def _build_providers() -> list[tuple[str, object]]:
    return [
        (
            "OpenRouter",
            OpenRouterProvider(
                get_env("OPENROUTER_API_KEY"),
                max_total=NORMALIZE_MAX_TOTAL_SECONDS,
            ),
        ),
        ("Kilo", KiloProvider(get_env("KILO_API_KEY"), max_total=NORMALIZE_MAX_TOTAL_SECONDS)),
    ]


def _normalize_batch(leads: list[dict]) -> tuple[list[dict], str, str]:
    prompt = NORMALIZE_PROMPT.format(leads_json=json.dumps(leads, ensure_ascii=False, indent=2))
    failures: list[str] = []
    for name, provider in _build_providers():
        started = monotonic()
        results = _normalize_with(provider, prompt)
        duration = monotonic() - started
        if results:
            return _merge_results(results, leads), name, " | ".join(failures)
        error = provider.last_error or "no usable leads"
        failures.append(f"{name} ({duration:.1f}s): {error}")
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
        normalize_lead_source(row)
        merged.append(row)
    for key, original in originals.items():
        if key not in seen:
            seen.add(key)
            merged.append(original)
    return [row for row in merged if _complete(row)]


def normalize_leads(leads: list[dict]) -> tuple[list[dict], str, str]:
    """Batch-normalize raw leads using OpenRouter LLM, with Kilo fallback.

    Tries OpenRouter first; if it fails or returns nothing, tries Kilo.
    Incomplete leads (missing any required field after normalization) are
    dropped so they never enter the next pipeline stage.
    """
    if not leads:
        raise RuntimeError("No leads to normalize")

    return _normalize_batch(_prepare_leads(leads))
