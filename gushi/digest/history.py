"""Compare selected public stories and restore earlier editions from Actions."""

import re
import unicodedata
from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any

from gushi.common.text import grams
from gushi.common.urls import canonical_url

WINDOW = 30
FILENAME = "story-history.json"
MIN_PASSAGE_WORDS = 20


def normalized(text: str) -> str:
    return re.sub(r"\W+", "", unicodedata.normalize("NFKC", text)).casefold()


def title_key(title: str) -> str:
    return re.sub(r"^(?:固始县?|县)", "", normalized(title))


def record(day: date, item: Any, source: dict[str, Any] | None = None) -> dict[str, Any]:
    source = source or {}
    return {
        "day": str(day),
        "url": item.url,
        "headline": item.title,
        "title": source.get("title", item.title),
        "excerpt": source.get("excerpt", "")[:350],
        "copy": " ".join(item.public_paragraphs())[:350],
        "cancelled": item.cancelled,
    }


class StoryIndex:
    def __init__(self, records: Iterable[dict[str, Any]] = ()) -> None:
        self.urls: dict[tuple[str, bool], str] = {}
        self.titles: dict[tuple[str, bool], str] = {}
        self.passages: list[tuple[set[str], bool, str]] = []
        self.headlines: list[str] = []
        self.excluded: dict[int, str] = {}
        for row in records:
            self.add(row)

    def add(self, row: dict[str, Any]) -> None:
        day = row["day"]
        status = row.get("cancelled", False)
        self.urls[canonical_url(row["url"]), status] = day
        self.headlines.append(row["headline"])
        for title in (row["title"], row["headline"]):
            key = title_key(title)
            if key and "政府采购意向" not in key:
                self.titles[key, status] = day
        for passage in (row["excerpt"], row["copy"]):
            words = grams(normalized(passage), 5)
            if len(words) >= MIN_PASSAGE_WORDS:
                self.passages.append((words, status, day))

    def match(self, url: str, title: str, text: str, cancelled: bool = False) -> str | None:
        hit = self.urls.get((canonical_url(url), cancelled)) or self.titles.get(
            (title_key(title), cancelled)
        )
        if hit:
            return hit
        words = grams(normalized(text[:600]), 5)
        if len(words) >= MIN_PASSAGE_WORDS:
            for other, status, day in self.passages:
                if status == cancelled and len(words & other) >= 0.55 * min(len(words), len(other)):
                    return day
        return None


def previous(records: list[dict[str, Any]], day: date) -> list[dict[str, Any]]:
    # A rerun edits the same issue. Do not suppress its own stories.
    return [
        r for r in records if day - timedelta(days=WINDOW) <= date.fromisoformat(r["day"]) < day
    ]
