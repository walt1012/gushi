"""Schedule news queries and filter their reports for digest candidates."""

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlsplit

from gushi.search.articles import read_report
from gushi.search.base import SITES, channel_for
from gushi.search.queries import QUERIES
from gushi.search.rules import LOCAL, NOISE


def news_queries(day: date):
    rotation = QUERIES["rotate"]
    for i in range(max(len(QUERIES[k]) for k in ("web", *SITES))):
        for channel in ("web", *SITES):
            if i < len(QUERIES[channel]):
                yield channel, QUERIES[channel][i]
    for i in range(2):
        yield "web", rotation[(day.toordinal() * 2 + i) % len(rotation)]


def find_news(search: Any, day: date) -> list[dict[str, Any]]:
    records = {}

    def add_results(results):
        for row in results:
            try:
                posted = date.fromisoformat(row["published_on"])
            except ValueError:
                continue
            title, text, host = row["title"], row["text"], row["host"]
            if (
                not day - timedelta(days=6) <= posted <= day
                or not title
                or not LOCAL.search(title + text)
            ):
                continue
            if (
                NOISE.search(title)
                or title in {"固始县", "固始县人民政府"}
                or "baike." in host
                or urlsplit(row["url"]).path in ("", "/")
                or len(text) < 30
            ):
                continue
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
            records.setdefault(row["url"], row)

    for channel, query in news_queries(day):
        add_results(search.query(channel, query))
    for platform in ("wechat", "douyin"):
        leads = [r for r in records.values() if r["channel"] == platform and len(r["text"]) >= 80]
        if not leads:
            continue
        best = max(leads, key=lambda r: (r["published_on"], len(r["text"])))
        topic = re.sub(r"[#@].*| - 抖音$", "", best["title"])[:26]
        if len(topic) >= 5:
            add_results(search.query("web", f"固始 {topic}"))
    rows = sorted(records.values(), key=lambda r: r["published_on"], reverse=True)
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(read_report, [r for r in rows if r["channel"] != "douyin"][:54]))
    return rows
