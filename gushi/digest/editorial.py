"""Select, deduplicate, and finalize digest stories."""

import re
from collections import Counter, defaultdict
from itertools import zip_longest

from gushi.common.text import grams
from gushi.common.urls import canonical_url
from gushi.digest.constants import MIN_LEAD_TEXT_LEN
from gushi.digest.notices import Notice, local_headline

ISSUE_STORY_TARGET = 7
MODEL_CANDIDATE_LIMIT = 30
MAX_WORD_SET_SIZE = 40


def story_title_key(title):
    return re.sub(r"[^\w]+", "", local_headline(title)).casefold()


def candidate_text(lead):
    if "政府采购意向" in lead["title"] and "备注 1 " in lead["text"]:
        return lead["text"].split("备注 1 ", 1)[1].split("本次公开", 1)[0].strip()
    return lead["text"]


def model_candidates(leads, confirmed, seen_stories=None):
    published_urls = {canonical_url(item.url) for item in confirmed}
    published_titles = {story_title_key(item.title) for item in confirmed}
    feeds = defaultdict(list)
    submissions = []
    seen = []
    for index, lead in enumerate(leads):
        if lead.get("submitted"):
            submissions.append(index)
            continue
        if (
            lead["detail"] != "article_read"
            or not lead.get("published_on")
            or len(lead["text"]) < MIN_LEAD_TEXT_LEN
            or canonical_url(lead["url"]) in published_urls
        ):
            continue
        text = candidate_text(lead)
        if seen_stories and (day := seen_stories.match(lead["url"], lead["title"], text)):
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
        feeds[lead["feed"]].append(index)
    mixed = [index for row in zip_longest(*feeds.values()) for index in row if index is not None]
    return mixed[:MODEL_CANDIDATE_LIMIT] + submissions


ROUTINE = re.compile(
    r"会议召开|会召开|召开.*会|研讨会|培训会|调研时|督导检查|党建|理论学习|梦想|随笔|评论[：:]"
)

SNOW = re.compile(r"清雪|除雪|扫雪|扫冰|闻雪而动|融雪|铲雪")

PUBLIC_SERVICE = re.compile(
    r"就业|招聘|带岗|停水|供水|供气|停电|通车|绕行|维修|招生|助学|义诊|补贴|救援|受困|送热饭|纠纷|地块|林地|排水|沟渠|农田"
)


def editorial_pool(leads, indices):
    """Keep useful local stories while limiting repetitive coverage."""

    def rank(i):
        row = leads[i]
        return (
            bool(PUBLIC_SERVICE.search(row["title"])),
            row.get("published_on", ""),
            len(row["text"]),
        )

    pool = []
    topics = Counter()
    for i in sorted(indices, key=rank, reverse=True):
        row = leads[i]
        if row.get("submitted"):
            pool.append(i)
            continue
        if ROUTINE.search(row["title"]):
            continue
        group = ""
        if SNOW.search(row["title"]):
            group = "snow"
        elif "采购" in row["feed"]:
            group = "procurement"
        if group:
            topics[group] += 1
            if topics[group] > (2 if group == "procurement" else 1):
                continue
        pool.append(i)
    return pool


def draft_stories(leads, drafts, confirmed):
    items = []
    selected = set()
    titles = {story_title_key(item.title) for item in confirmed}
    for index, draft in drafts.items():
        if len(confirmed) + len(items) >= ISSUE_STORY_TARGET:
            break
        lead = leads[index]
        title = story_title_key(draft["headline"])
        if lead.get("submitted") or title in titles:
            continue
        item = Notice.from_input(
            {
                "title": draft["headline"],
                "paragraphs": draft["paragraphs"],
                "posted_on": lead["published_on"],
                "source": lead["source"],
                "url": lead["url"],
            }
        )
        titles.add(title)
        items.append(item)
        selected.add(index)
    return items, selected
