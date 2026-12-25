"""Normalize raw leads into structured records using Cloudflare LLM + Kilo fallback.

Takes raw leads from any source (LLM search API or fixed HTTP source) and
asks Cloudflare (with Kilo fallback) to return a clean, structured JSON array.
This keeps the pipeline free of hand-coded field normalization logic.
"""

import json

from gushi.infra.config import NORMALIZE_MAX_TOTAL_SECONDS
from gushi.infra.providers import CloudflareProvider, KiloProvider
from gushi.infra.utils import canonical_url
from gushi.infra.utils.env import get_env
from gushi.infra.utils.logging import get_logger

logger = get_logger("normalize")

NORMALIZE_PROMPT = """你是一个新闻线索整理助手。用户会给你一些原始的新闻线索（可能包含标题、正文片段、来源、发布时间等，但格式不统一，有些字段可能缺失）。

请将每条线索整理为结构化JSON数组，每项包含以下字段，所有字段都必须保留，不能丢弃：
- url: 原始链接
- title: 标题（简洁，中文）
- text: 正文摘要（100-300字）
- published_on: 发布日期（YYYY-MM-DD，如果无法确定则留空字符串）
- source: 来源名称（原样保留）
- feed: 来源栏目/频道（原样保留）
- detail: 详情类型（article_read / search_snippet，原样保留）

只输出JSON数组，不要Markdown代码块。如果某条线索无法整理，跳过它。

请整理以下线索：
{leads_json}"""


def _try_normalize(provider, prompt: str) -> list[dict]:
    """Ask a single provider to normalize leads; return [] on any failure."""
    name = provider.PROVIDER_NAME or provider.__class__.__name__
    try:
        results = provider.query("web", "", system_prompt=prompt)
    except Exception as error:
        logger.warning("Normalize %s failed: %s: %s", name, type(error).__name__, error)
        return []
    if results:
        logger.info("Normalize · %s · %d leads", name, len(results))
        return results
    logger.warning("Normalize · %s · failed: %s", name, provider.last_error or "no usable leads")
    return []


def _normalize_with(provider, prompt: str) -> list[dict]:
    try:
        return _try_normalize(provider, prompt)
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
        seen.add(key)
        original = originals.get(key)
        if original:
            for field in ("channel", "host", "feed", "source", "detail", "published_on"):
                if not row.get(field) and original.get(field):
                    row[field] = original[field]
            if len(original.get("text", "")) > len(row.get("text", "")):
                row["text"] = original["text"]
            if not row.get("title"):
                row["title"] = original.get("title", "")
        merged.append(row)
    for key, original in originals.items():
        if key not in seen:
            seen.add(key)
            merged.append(original)
    return merged


def normalize_leads(leads: list[dict]) -> list[dict]:
    """Batch-normalize raw leads using Cloudflare LLM, with Kilo fallback.

    Tries Cloudflare first; if it fails or returns nothing, tries Kilo.
    Returns the normalized results merged with any original leads that the
    model omitted, or [] if both providers fail.
    """
    if not leads:
        return leads
    cloudflare_key = get_env("CLOUDFLARE_API_KEY")
    kilo_key = get_env("KILO_API_KEY")
    if not cloudflare_key and not kilo_key:
        return leads

    prompt = NORMALIZE_PROMPT.format(leads_json=json.dumps(leads, ensure_ascii=False, indent=2))

    providers: list[tuple[str, object]] = []
    if cloudflare_key:
        providers.append(
            (
                "Cloudflare",
                CloudflareProvider(
                    cloudflare_key,
                    get_env("CLOUDFLARE_ACCOUNT_ID"),
                    max_total=NORMALIZE_MAX_TOTAL_SECONDS,
                ),
            )
        )
    if kilo_key:
        providers.append(("Kilo", KiloProvider(kilo_key, max_total=NORMALIZE_MAX_TOTAL_SECONDS)))

    failures: list[str] = []
    for name, provider in providers:
        results = _normalize_with(provider, prompt)
        if results:
            return _merge_results(results, leads)
        failures.append(f"{name}: {provider.last_error or 'no usable leads'}")

    raise RuntimeError("Lead normalization failed: " + " | ".join(failures))
