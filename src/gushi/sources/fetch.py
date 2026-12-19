"""Fixed source fetching (sources.json handling)."""

import json
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from html import escape
from itertools import zip_longest
from pathlib import Path
from shutil import copyfile
from time import sleep
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from gushi.config import (
    CHINA,
    DATE_ISO_LEN,
    MIN_LEAD_TEXT_LEN,
    MAX_WORD_SET_SIZE,
    ROUTINE_PATTERN,
    SNOW_PATTERN,
    PUBLIC_SERVICE_PATTERN,
    ISSUE_STORY_TARGET,
    MODEL_CANDIDATE_LIMIT,
    MAX_RETRY_AFTER_SECONDS,
    EVIDENCE_LEN_MIN,
    EVIDENCE_LEN_MAX,
    HEADLINE_LEN_MIN,
    HEADLINE_LEN_MAX,
    PARAGRAPHS_MIN,
    PARAGRAPHS_MAX,
    PARAGRAPH_LEN_MAX,
    NEMOTRON_ULTRA_MODEL,
    GEMINI_ENDPOINT,
    OPENROUTER_ENDPOINT,
    KILO_ENDPOINT,
    DEFAULT_GEMINI_MODELS,
    KILO_MODELS,
    OPENROUTER_MODELS,
)
from gushi.utils import clean, public_url, canonical_url, story_title_key, local_headline, grams
from gushi.utils.exceptions import InvalidListFormat
from gushi.models.notices import Notice
from gushi.models.leads import candidate_text, model_candidates, editorial_pool
from gushi.models.history import StoryIndex
from gushi.models.drafts import (
    Draft,
    DraftBatch,
    prepare_drafts,
    draft_stories,
    clean_draft_copy,
    supported_details,
    editorial_models,
)


def load_list(path):
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, list) or not all(isinstance(row, dict) for row in value):
        raise InvalidListFormat(path.name)
    return value


def fetch_page(url, origin):
    response = requests.get(
        url,
        timeout=(5, 10),
        headers={"User-Agent": "GushiLifeDigest/1.0 (public notices)"},
    )
    response.raise_for_status()
    if urlsplit(response.url).netloc.lower() != origin:
        raise ValueError("The page redirected to a different host")
    return BeautifulSoup(response.content, "html.parser"), response.url


def publication_date(page, selector=None):
    stamp = page.select_one(selector) if selector else page
    if stamp:
        text = stamp.get("datetime") or stamp.get("content") or stamp.get_text(" ", strip=True)
        match = re.search(r"(?<!\d)(\d{4})[-年/.](\d{1,2})[-月/.](\d{1,2})(?!\d)", text)
        if match:
            try:
                return date(*(int(part) for part in match.groups()))
            except ValueError:
                pass


def article_text(article, article_url, source, origin):
    body = article.select_one(source["article_selector"])
    text = clean(body.get_text(" ", strip=True)) if body else ""
    if text or not (prefix := source.get("fragment_prefix")):
        return text

    for script in article.select("script:not([src])"):
        match = re.search(r"""\$.get\(\s*["']([^\"'?#]+\.htm)["']""", script.string or "")
        if match and match[1].startswith(prefix):
            fragment, _ = fetch_page(urljoin(article_url, match[1]), origin)
            return clean(fragment.get_text(" ", strip=True))
    return ""


def fetch_listing(source):
    last_error = ValueError("A valid HTTPS feed URL is required")
    for url in (source["url"], *source.get("fallback_urls", [])):
        try:
            base_url = public_url(url)
            if not base_url:
                raise ValueError("A valid HTTPS feed URL is required")
            origin = urlsplit(base_url).netloc.lower()
            try:
                page, final_url = fetch_page(base_url, origin)
            except requests.Timeout:
                page, final_url = fetch_page(base_url, origin)
            if links := page.select(source["link_selector"]):
                return base_url, final_url, origin, links
            raise ValueError("The feed link selector did not match any links")
        except (requests.RequestException, ValueError) as error:
            last_error = error
    raise last_error


def discover(source, today):
    base_url, final_url, origin, links = fetch_listing(source)
    listing_date = source.get("date_in_listing")
    regions = source.get("region", ["固始"])
    cutoff = today - timedelta(days=source.get("recent_days", 7) - 1)
    matches = {}
    stale_entries = 0
    for link in links:
        listing = clean(link.get_text(" ", strip=True))
        title = clean(link.get("title")) or listing
        if not title or (regions and not any(word in title for word in regions)):
            continue
        if (keywords := source.get("keywords")) and not any(word in title for word in keywords):
            continue
        url = public_url(urljoin(final_url, link.get("href", "")))
        if url and urlsplit(url).netloc.lower() == origin and url != base_url:
            published = publication_date(link.parent, listing_date) if listing_date else None
            if published and not cutoff <= published <= today:
                stale_entries += 1
                continue
            matches[url] = {
                "url": url,
                "title": title[:100],
                "text": listing[:340],
                "detail": "listing_summary",
                "date": published,
            }
    entries = []
    unverified_dates = 0
    date_selector = source.get("date_selector")
    for entry in list(matches.values())[:12]:
        published = entry.pop("date")
        article = None
        if source.get("article_selector") or date_selector:
            try:
                article, _ = fetch_page(entry["url"], origin)
            except (requests.RequestException, ValueError):
                entry["detail"] = "article_unavailable"
        if article is not None and date_selector:
            published = publication_date(article, date_selector) or published
        if date_selector or listing_date:
            if published is None:
                unverified_dates += 1
                continue
            if not cutoff <= published <= today:
                stale_entries += 1
                continue
            entry["published_on"] = str(published)
        if article is not None and source.get("article_selector"):
            try:
                if text := article_text(article, entry["url"], source, origin):
                    entry["text"] = text[:2200]
                    entry["detail"] = "article_read"
            except (requests.RequestException, ValueError):
                entry["detail"] = "article_unavailable"
        if article is not None and (selector := source.get("title_selector")):
            if node := article.select_one(selector):
                entry["title"] = clean(node.get_text(" ", strip=True)) or entry["title"]
        if article is not None and (selector := source.get("publisher_selector")):
            if node := article.select_one(selector):
                entry["publisher"] = clean(node.get_text(" ", strip=True))
        entries.append(entry)
    return len(links), entries, unverified_dates, stale_entries


def collect(sources, today):
    checks = []
    leads = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        pending = [pool.submit(discover, source, today) for source in sources]
        for source, result in zip(sources, pending):
            try:
                scanned, matches, unverified, stale = result.result()
                status = f"Fetched · {scanned} links · {len(matches)} leads"
                if unverified or stale:
                    status += f" · {unverified} unverified dates · {stale} outside the date range"
                checks.append((source["name"], status))
                for match in matches:
                    leads.append(
                        {
                            **match,
                            "feed": source["name"],
                            "source": match.get("publisher") or source["name"],
                        }
                    )
            except (requests.RequestException, KeyError, ValueError) as error:
                http = getattr(error, "response", None)
                reason = f"HTTP {http.status_code}" if http is not None else type(error).__name__
                checks.append((source.get("name", "Unnamed feed"), f"Fetch failed · {reason}"))
    return checks, leads


def submitted_lead(text, url):
    if not (text := clean(text)):
        return None
    return {
        "title": "编辑提交的原通知",
        "source": "原文投稿",
        "url": public_url(url),
        "detail": "submitted_notice",
        "text": text[:1600],
        "submitted": True,
    }
    return None