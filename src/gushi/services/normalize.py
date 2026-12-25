"""Normalize raw leads into structured records using Cloudflare LLM + Kilo fallback.

Takes raw leads from any source (LLM search API or fixed HTTP source) and
asks Cloudflare (with Kilo fallback) to return a clean, structured JSON array.
This keeps the pipeline free of hand-coded field normalization logic.
"""

import json

from gushi.infra.providers import CloudflareProvider, KiloProvider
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
        logger.info("Normalize %s · %d leads", name, len(results))
        return results
    logger.warning(
        "Normalize %s returned no usable leads · %s · stats=%s",
        name,
        provider.last_error or "unknown",
        provider.stats,
    )
    return []


def normalize_leads(leads: list[dict]) -> list[dict]:
    """Batch-normalize raw leads using Cloudflare LLM, with Kilo fallback.

    Tries Cloudflare first; if it fails or returns nothing, tries Kilo.
    Returns the normalized results, or [] if both providers fail.
    """
    if not leads:
        return leads
    cloudflare_key = get_env("CLOUDFLARE_API_KEY")
    kilo_key = get_env("KILO_API_KEY")
    if not cloudflare_key and not kilo_key:
        return leads

    prompt = NORMALIZE_PROMPT.format(leads_json=json.dumps(leads, ensure_ascii=False, indent=2))

    results: list[dict] = []
    if cloudflare_key:
        results = _try_normalize(
            CloudflareProvider(cloudflare_key, get_env("CLOUDFLARE_ACCOUNT_ID")), prompt
        )
    if not results and kilo_key:
        results = _try_normalize(KiloProvider(kilo_key), prompt)

    return results
