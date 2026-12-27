"""News discovery: query generation, report reading, and candidate collection."""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import requests

from gushi.infra.config import LOCAL_PATTERN as LOCAL
from gushi.infra.config import NOISE_PATTERN as NOISE
from gushi.infra.config import SITES, WECHAT_GENERIC_SOURCES
from gushi.infra.utils import channel_for, clean, grams, site_name
from gushi.services.fetch import article_page

BARE_HOST = re.compile(r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

# Business prompt for LLM-based search fallback providers.
SEARCH_SYSTEM_PROMPT = """你是一个专注于河南省固始县本地新闻的中文搜索引擎。
当前日期是 {current_date}。
用户会给出一个查询词，请返回 JSON 格式的搜索结果数组。
每个结果必须包含 url、title、snippet、published_on、source 五个字段。
published_on 是文章发布日期，格式为 YYYY-MM-DD；无法确定时留空，不要编造。
source 是发布网站或公众号名称，用中文写，无法确定时留空。
url 必须是真实可访问的 HTTPS 链接，不要编造不存在的网址。
title 和 snippet 必须是中文，与固始县相关。
{site_hint}
如果不确定或没有相关结果，返回空数组 []。
输出只包含 JSON，不要包含 Markdown 代码块标记。"""

QUERIES = json.loads(
    (Path(__file__).resolve().parent / "search_queries.json").read_text(encoding="utf-8")
)


def news_queries(day: date):
    for channel in ("web", *SITES):
        if queries := [query.strip() for query in QUERIES[channel] if query.strip()]:
            yield channel, " OR ".join(dict.fromkeys(queries))

    rotation = QUERIES["rotate"]
    first = (day.toordinal() * 2) % len(rotation)
    second = (first + 1) % len(rotation)
    yield "web", " OR ".join(dict.fromkeys((rotation[first], rotation[second])))


def read_report(row: dict[str, Any], session: requests.Session | None = None) -> None:
    if row["channel"] == "douyin":
        return
    text, metadata = article_page(row["url"], session)
    if row["channel"] == "wechat":
        if metadata.get("account"):
            row["source"] = metadata["account"]
        elif row.get("source") in WECHAT_GENERIC_SOURCES:
            row["source"] = ""
    elif metadata.get("site"):
        if not row.get("source") or row["source"] in {"无", row.get("host", "")}:
            row["source"] = metadata["site"]
    if metadata.get("published_on") and not row.get("published_on"):
        row["published_on"] = metadata["published_on"]
    if len(text) < 70 or not LOCAL.search(text + row["title"]):
        return
    if len(grams(text) & grams(row["text"] + row["title"])) < 10:
        return
    start = max(0, text.find("固始") - 450) if "固始" not in row["title"] else 0
    # Capture the full article body here; downstream phases decide how much to show.
    row["text"] = text[start:]
    row["detail"] = "article_read"


def _add_result(results: dict, row: dict[str, Any], day: date) -> None:
    """Register a search result; keep incomplete dates for normalization to fill."""
    posted = None
    if row.get("published_on"):
        try:
            posted = date.fromisoformat(row["published_on"])
        except (TypeError, ValueError):
            posted = None
    if posted and not day - timedelta(days=6) <= posted <= day:
        return
    row["published_on"] = posted.isoformat() if posted else ""
    title, text, host = row["title"], row["text"], row["host"]
    if not title or not LOCAL.search(title + text):
        return
    if (
        NOISE.search(title)
        or title in {"固始县", "固始县人民政府"}
        or "baike." in host
        or urlsplit(row["url"]).path in ("", "/")
        or len(text) < 30
    ):
        return
    channel_name = channel_for(host)
    source = clean(row.get("source"))
    if source == "无" or BARE_HOST.fullmatch(source):
        source = ""
    if channel_name == "wechat":
        row["source"] = "" if source in WECHAT_GENERIC_SOURCES else source
    elif channel_name == "douyin":
        row["source"] = "抖音" if source in {"", "抖音"} else source
    else:
        row["source"] = source or site_name(host)
    row.update(channel=channel_name, feed="搜索 " + channel_name, detail="search_snippet")
    results.setdefault(row["url"], row)


def _collect_followup_topics(records: dict[str, dict[str, Any]]) -> list[str]:
    """Extract follow-up topics from top WeChat/Douyin leads."""
    topics = []
    for platform in ("wechat", "douyin"):
        leads = [r for r in records.values() if r["channel"] == platform and len(r["text"]) >= 80]
        if not leads:
            continue
        best = max(leads, key=lambda r: (r["published_on"], len(r["text"])))
        topic = re.sub(r"[#@].*| - 抖音$", "", best["title"])[:26]
        if len(topic) >= 5:
            topics.append(topic)
    return topics


def _read_reports(rows: list[dict[str, Any]]) -> None:
    """Concurrently read article bodies for the top non-Douyin candidates."""
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(
            pool.map(
                read_report,
                [r for r in rows if r["channel"] != "douyin"][:54],
            )
        )


def find_news(search: Any, day: date) -> list[dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}

    def add_results(results):
        for row in results:
            _add_result(records, row, day)

    today = day.isoformat()
    for channel, query in news_queries(day):
        site_hint = f" 只返回 {SITES[channel]} 域名下的页面。" if channel in SITES else ""
        prompt = SEARCH_SYSTEM_PROMPT.format(current_date=today, site_hint=site_hint)
        add_results(search.query(channel, query, system_prompt=prompt))
    if hasattr(search, "flush_merged"):
        add_results(search.flush_merged())

    followup_topics = _collect_followup_topics(records)
    if followup_topics:
        combined = " 或 ".join(followup_topics)[:30]
        site_hint = ""
        prompt = SEARCH_SYSTEM_PROMPT.format(current_date=today, site_hint=site_hint)
        add_results(search.query("web", f"固始 {combined}", system_prompt=prompt))
        if hasattr(search, "flush_merged"):
            add_results(search.flush_merged())

    rows = sorted(records.values(), key=lambda r: r["published_on"], reverse=True)
    _read_reports(rows)
    return rows
