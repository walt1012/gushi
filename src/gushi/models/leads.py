"""Lead data model and candidate selection."""

import re
from collections import Counter, defaultdict
from itertools import zip_longest
from typing import Any, TypedDict

from gushi.infra.config import (
    GUSHI_TOWNSHIPS,
    ISSUE_STORY_TARGET,
    MAX_WORD_SET_SIZE,
    MIN_LEAD_TEXT_LEN,
    MODEL_CANDIDATE_LIMIT,
    PUBLIC_SERVICE_PATTERN,
    RECRUIT_PATTERN,
    ROUTINE_PATTERN,
    SNOW_PATTERN,
    SOURCE_LIMIT,
    TOWNSHIP_LIMIT,
)
from gushi.infra.utils import canonical_url, grams, story_title_key

_PLACE_PATTERN = re.compile(r"(?:^|[，。、；：\s“”\"'（(])([\u4e00-\u9fff]{2,4}(?:乡|镇|街道|村))")
_PLACE_EXCLUDE = {
    "家乡",
    "返乡",
    "下乡",
    "老乡",
    "同乡",
    "城乡",
    "城镇",
    "乡镇",
    "农村",
    "乡村",
    "新村",
}


class LeadRequired(TypedDict):
    url: str
    title: str
    text: str


class Lead(LeadRequired, total=False):
    """A search or feed lead passed between pipeline stages."""

    host: str
    source: str
    published_on: str
    feed: str
    detail: str
    channel: str


def candidate_text(lead: Lead) -> str:
    """Extract distinguishing text for procurement notices with same title."""
    if "政府采购意向" in lead["title"] and "备注 1 " in lead["text"]:
        return lead["text"].split("备注 1 ", 1)[1].split("本次公开", 1)[0].strip()
    return lead["text"]


def model_candidates(
    leads: list[Lead],
    confirmed: list[Any],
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
        title = story_title_key(lead["title"])
        if text != lead["text"]:
            title += story_title_key(text[:55])
        if not title or title in published_titles:
            continue
        words = grams(text[:1100], 7)
        if len(words) > MAX_WORD_SET_SIZE:
            if any(len(words & other) > 0.54 * min(len(words), len(other)) for other in seen):
                continue
            seen.append(words)
        published_urls.add(canonical_url(lead["url"]))
        published_titles.add(title)
        feeds[lead.get("channel") or lead["feed"]].append(index)
    mixed = [index for row in zip_longest(*feeds.values()) for index in row if index is not None]
    return mixed[:MODEL_CANDIDATE_LIMIT]


def township_of(row: Lead) -> str:
    """Return the place a lead is mainly about (known township or generic 乡/镇/街道/村)."""
    for haystack in (row.get("title", ""), row.get("text", "")[:160]):
        for township in GUSHI_TOWNSHIPS:
            if township in haystack:
                return township
    for haystack in (row.get("title", ""), row.get("text", "")[:160]):
        match = _PLACE_PATTERN.search(re.sub(r"固始县?", "", haystack))
        if match and match.group(1) not in _PLACE_EXCLUDE:
            return match.group(1)
    return ""


def editorial_pool(leads: list[Lead], indices: list[int]) -> list[int]:
    """Retain different angles on local life while keeping repeated coverage out."""

    def rank(i: int) -> tuple:
        row = leads[i]
        title = row["title"]
        return (
            bool(PUBLIC_SERVICE_PATTERN.search(title)),
            row.get("published_on", ""),
            len(row["text"]),
        )

    limits = {"procurement": 2, "snow": 1, "douyin": 2, "recruit": 1, "routine": 2}
    pool = []
    skipped_feed = []
    topics = Counter()
    townships = Counter()
    feeds = Counter()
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
        township = township_of(row)
        feed = row.get("feed") or ""
        if group and topics[group] >= limits.get(group, 2):
            continue
        if township and townships[township] >= TOWNSHIP_LIMIT:
            continue
        if feed and feeds[feed] >= SOURCE_LIMIT:
            skipped_feed.append(i)
            continue
        if group:
            topics[group] += 1
        if township:
            townships[township] += 1
        if feed:
            feeds[feed] += 1
        pool.append(i)
    if len(pool) < ISSUE_STORY_TARGET:
        pool.extend(skipped_feed[: ISSUE_STORY_TARGET - len(pool)])
    return pool
