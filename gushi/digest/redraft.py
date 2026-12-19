"""Recheck the sources of a same-day GitHub digest without another search."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from bs4 import BeautifulSoup

from gushi.common.text import grams
from gushi.common.urls import public_url
from gushi.digest.constants import MIN_LEAD_TEXT_LEN
from gushi.digest.history_today import HistoryEvent
from gushi.search.articles import article_body

MIN_GRAM_OVERLAP = 8


def reread(candidate):
    url = public_url(candidate["url"])
    if not url:
        return None
    body = article_body(url)
    excerpt = candidate["excerpt"]
    if len(body) < MIN_LEAD_TEXT_LEN or len(grams(body) & grams(excerpt)) < MIN_GRAM_OVERLAP:
        return None
    start = max(0, body.find(excerpt[:30]) - 160)
    return {
        "title": candidate["title"],
        "source": candidate["source"],
        "url": url,
        "feed": candidate["source"],
        "channel": candidate["channel"],
        "text": body[start : start + 2200],
        "published_on": candidate["date"],
        "detail": "article_read",
    }


def replay(path: Path, day):
    previous = json.loads((path / "edition.json").read_text(encoding="utf-8"))
    if previous["date"] != day.isoformat() or previous["demo"]:
        raise ValueError("Redrafting requires a live edition from today.")
    candidates = json.loads((path / "candidates.json").read_text(encoding="utf-8"))
    with ThreadPoolExecutor(max_workers=6) as pool:
        leads = [r for r in pool.map(reread, candidates[:30]) if r]
    history = None
    section = BeautifulSoup(previous["content"], "html.parser").select_one("section.history")
    if section:
        stamp = section.select_one("strong")
        year = int(stamp.get_text().split("年")[0])
        link = section.select_one("a")
        url = public_url(link["href"])
        if url and stamp.get_text() == f"{year}年{day.month}月{day.day}日" and 0 < year < day.year:
            history = HistoryEvent(
                year,
                str(stamp.next_sibling).lstrip("，"),
                link.get_text().removeprefix("资料 · "),
                url,
            )
    checks = [
        (
            "Same-day redraft",
            f"{len(candidates)} original candidates · {len(leads)} articles reread",
        )
    ]
    return checks, leads, history
