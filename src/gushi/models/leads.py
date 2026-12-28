"""Lead data model and candidate selection."""

from collections import Counter, defaultdict
from datetime import date
from itertools import zip_longest
from typing import Any

from gushi.infra.config import (
    MAX_WORD_SET_SIZE,
    MIN_LEAD_TEXT_LEN,
    MODEL_CANDIDATE_LIMIT,
    PUBLIC_SERVICE_PATTERN,
    RECRUIT_PATTERN,
    ROUTINE_PATTERN,
    SNOW_PATTERN,
)
from gushi.infra.utils import canonical_url, grams
from gushi.infra.utils import title_key as story_title_key
from gushi.models.story_index import StoryIndex


def candidate_text(lead: dict) -> str:
    """Extract distinguishing text for procurement notices with same title."""
    if "政府采购意向" in lead["title"] and "备注 1 " in lead["text"]:
        return lead["text"].split("备注 1 ", 1)[1].split("本次公开", 1)[0].strip()
    return lead["text"]


def model_candidates(
    leads: list[dict],
    confirmed: list[Any],
    seen_stories: StoryIndex | None = None,
    today: date | None = None,
) -> list[int]:
    """Select candidate indices for editorial review."""
    published_urls = {canonical_url(item.url) for item in confirmed}
    published_titles = {story_title_key(item.title) for item in confirmed}
    feeds = defaultdict(list)
    seen = []
    for index, lead in enumerate(leads):
        if (
            lead.get("detail", "search_snippet") not in ("article_read", "search_snippet")
            or not lead.get("published_on")
            or len(lead["text"]) < MIN_LEAD_TEXT_LEN
            or canonical_url(lead["url"]) in published_urls
        ):
            continue
        text = candidate_text(lead)
        if seen_stories and (
            day := seen_stories.match(lead["url"], lead["title"], text, today=today)
        ):
            seen_stories.excluded[index] = day
            continue
        title = story_title_key(lead["title"])
        if text != lead["text"]:
            title += story_title_key(text[:55])
        if not title or title in published_titles:
            continue
        words = grams(text[:1100], 7)
        if len(words) > MAX_WORD_SET_SIZE and any(
            len(words & other) > 0.54 * min(len(words), len(other)) for other in seen
        ):
            continue
        if len(words) > MAX_WORD_SET_SIZE:
            seen.append(words)
        published_urls.add(canonical_url(lead["url"]))
        published_titles.add(title)
        feeds[lead.get("channel") or lead["feed"]].append(index)
    mixed = [index for row in zip_longest(*feeds.values()) for index in row if index is not None]
    return mixed[:MODEL_CANDIDATE_LIMIT]


def editorial_pool(leads: list[dict], indices: list[int]) -> list[int]:
    """Retain different angles on local life while keeping repeated coverage out."""

    def rank(i: int) -> tuple:
        row = leads[i]
        title = row["title"]
        return (
            bool(PUBLIC_SERVICE_PATTERN.search(title)),
            row.get("published_on", ""),
            len(row["text"]),
        )

    pool = []
    topics = Counter()
    for i in sorted(indices, key=rank, reverse=True):
        row = leads[i]
        group = ""
        if row.get("channel") == "douyin":
            group = "douyin"
        elif ROUTINE_PATTERN.search(row["title"]):
            group = "routine"
        elif SNOW_PATTERN.search(row["title"]):
            group = "snow"
        elif RECRUIT_PATTERN.search(row["title"]):
            group = "recruit"
        elif "采购" in row["feed"]:
            group = "procurement"
        if group:
            topics[group] += 1
            limit = {"procurement": 2, "snow": 1, "douyin": 2, "recruit": 1}.get(group, 2)
            if topics[group] > limit:
                continue
        pool.append(i)
    return pool
