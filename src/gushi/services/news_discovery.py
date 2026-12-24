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
from gushi.infra.config import SITES
from gushi.infra.utils import channel_for, grams
from gushi.services.fetch import article_body

QUERIES = json.loads(
    (Path(__file__).resolve().parent.parent / "infra" / "providers" / "search_queries.json").read_text(
        encoding="utf-8"
    )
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
    text = article_body(row["url"], session)
    if len(text) < 70 or not LOCAL.search(text + row["title"]):
        return
    if len(grams(text) & grams(row["text"] + row["title"])) < 10:
        return
    start = max(0, text.find("固始") - 450) if "固始" not in row["title"] else 0
    row["text"] = text[start : start + 2200]
    row["detail"] = "article_read"


def _add_result(results: dict, row: dict[str, Any], day: date) -> None:
    """Validate and register a single search result into ``results`` keyed by URL."""
    try:
        posted = date.fromisoformat(row["published_on"])
    except ValueError:
        return
    title, text, host = row["title"], row["text"], row["host"]
    if (
        not day - timedelta(days=6) <= posted <= day
        or not title
        or not LOCAL.search(title + text)
    ):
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
    if channel_name == "wechat":
        row["source"] = "微信公众号"
    elif channel_name == "douyin":
        row["source"] = "抖音"
    elif row["source"] == "无":
        row["source"] = host
    row.update(
        channel=channel_name, feed="Qianfan " + channel_name, detail="search_snippet"
    )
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
    session = requests.Session()
    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(
                pool.map(
                    lambda r: read_report(r, session),
                    [r for r in rows if r["channel"] != "douyin"][:54],
                )
            )
    finally:
        session.close()


def find_news(search: Any, day: date) -> list[dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}

    def add_results(results):
        for row in results:
            _add_result(records, row, day)

    for channel, query in news_queries(day):
        try:
            add_results(search.query(channel, query))
        except Exception:
            # Search provider failed - skip this query, continue with others
            pass
    if hasattr(search, "flush_merged"):
        try:
            add_results(search.flush_merged())
        except Exception:
            pass

    followup_topics = _collect_followup_topics(records)
    if followup_topics:
        combined = " 或 ".join(followup_topics)[:30]
        add_results(search.query("web", f"固始 {combined}"))
        if hasattr(search, "flush_merged"):
            add_results(search.flush_merged())

    rows = sorted(records.values(), key=lambda r: r["published_on"], reverse=True)
    _read_reports(rows)
    return rows
