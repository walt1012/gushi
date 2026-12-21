"""In-memory repeat detection for selected news stories."""

from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any

from gushi.config import HISTORY_WINDOW_DAYS, MIN_PASSAGE_WORDS
from gushi.utils import canonical_url, grams, normalized, title_key


class StoryIndex:
    def __init__(self, records: Iterable[dict[str, Any]] = ()) -> None:
        self.urls: dict[tuple[str, bool], str] = {}
        self.titles: dict[tuple[str, bool], str] = {}
        self.passages: list[tuple[set[str], bool, str]] = []
        self.headlines: list[str] = []
        self.excluded: dict[int, str] = {}
        # Inverted index: gram -> list of passage indices for fast matching.
        self._gram_index: dict[str, list[int]] = {}
        for row in records:
            self.add(row)

    def add(self, row: dict[str, Any]) -> None:
        day = row["day"]
        status = row.get("cancelled", False)
        self.urls[(canonical_url(row["url"]), status)] = day
        self.headlines.append(row["headline"])
        for title in (row["title"], row["headline"]):
            key = title_key(title)
            if key and "政府采购意向" not in key:
                self.titles[(key, status)] = day
        for passage in (row["excerpt"], row["copy"]):
            words = grams(normalized(passage), 5)
            if len(words) >= MIN_PASSAGE_WORDS:
                idx = len(self.passages)
                self.passages.append((words, status, day))
                for gram in words:
                    self._gram_index.setdefault(gram, []).append(idx)

    def match(
        self,
        url: str,
        title: str,
        text: str,
        cancelled: bool = False,
        today: date | None = None,
    ) -> str | None:
        hit = self.urls.get((canonical_url(url), cancelled)) or self.titles.get(
            (title_key(title), cancelled)
        )
        if hit and (today is None or hit != str(today)):
            return hit
        words = grams(normalized(text[:600]), 5)
        if len(words) < MIN_PASSAGE_WORDS:
            return None
        candidate_indices: set[int] = set()
        for gram in words:
            candidate_indices.update(self._gram_index.get(gram, ()))
        for idx in candidate_indices:
            other, status, day = self.passages[idx]
            if today is not None and day == str(today):
                continue
            if status == cancelled and len(words & other) >= 0.55 * min(len(words), len(other)):
                return day
        return None


def previous(records: list[dict[str, Any]], day: Any) -> list[dict[str, Any]]:
    result = []
    for r in records:
        try:
            day_value = date.fromisoformat(r["day"])
        except (ValueError, KeyError, TypeError):
            # 归档数据损坏：跳过该条目，不中断整体重建。
            continue
        if day - timedelta(days=HISTORY_WINDOW_DAYS) <= day_value < day:
            result.append(r)
    return result


def record(day: Any, item: Any, source: dict[str, Any] | None = None) -> dict[str, Any]:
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
