"""Recheck the sources of a same-day GitHub digest without another search."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from bs4 import BeautifulSoup

from gushi.history import HistoryEvent
from gushi.search import article_body, grams, public_url

MIN_LEAD_TEXT_LEN = 45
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
        date_match = (
            re.fullmatch(r"(公元前)?(\d+)年(\d+)月(\d+)日", stamp.get_text()) if stamp else None
        )
        if date_match:
            year = int(date_match[2]) * (-1 if date_match[1] else 1)
            month, day_of_month = int(date_match[3]), int(date_match[4])
            link = section.select_one("a")
            url = public_url(link["href"]) if link and link.get("href") else ""
            if (
                (month, day_of_month) == (day.month, day.day)
                and year != 0
                and year < day.year
            ):
                history = HistoryEvent(
                    year,
                    str(stamp.next_sibling).lstrip("，"),
                    link.get_text().removeprefix("资料 · ") if link else "",
                    url,
                )
    checks = [
        (
            "Same-day redraft",
            f"{len(candidates)} original candidates · {len(leads)} articles reread",
        )
    ]
    return checks, leads, history
