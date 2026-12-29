"""Rolling index of previously covered stories for repeat detection."""

from collections.abc import Iterable
from datetime import date
from typing import Any

from gushi.infra.config import MIN_PASSAGE_WORDS
from gushi.infra.utils import canonical_url, grams, normalized, title_key


def filter_new_leads(leads: list[dict], seen_stories: "StoryIndex | None", day: date):
    if seen_stories is None:
        return leads, 0
    kept = []
    skipped = 0
    for lead in leads:
        if seen_stories.match(
            lead.get("url", ""),
            lead.get("title", ""),
            lead.get("text", ""),
            today=day,
        ):
            skipped += 1
            continue
        kept.append(lead)
    return kept, skipped


class StoryIndex:
    def __init__(self, records: Iterable[dict[str, Any]] = ()) -> None:
        self.urls: dict[tuple[str, bool], str] = {}
        self.titles: dict[tuple[str, bool], str] = {}
        self.passages: list[tuple[set[str], bool, str]] = []
        self.headlines: list[str] = []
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
