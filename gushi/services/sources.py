"""Load source lists and inbox data from JSON files."""

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from enum import Enum, auto
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from gushi.config import PROJECT_ROOT
from gushi.services.web import FetchError, fetch_html
from gushi.utils import clean, public_url
from gushi.utils.dates import parse_date
from gushi.utils.exceptions import InvalidListFormat

ASSETS = PROJECT_ROOT / "assets"


class SourceCheck(NamedTuple):
    name: str
    status: str
    leads: int = 0
    failed: bool = False


class EntryOutcome(Enum):
    OK = auto()
    STALE = auto()
    UNVERIFIED = auto()


class DiscoveryResult(NamedTuple):
    scanned: int
    entries: list[dict]
    unverified_dates: int
    stale_entries: int


def load_sources(path: Path | None = None) -> list[dict]:
    """Load source list from assets/sources.json."""
    if path is None:
        path = ASSETS / "sources.json"
    return load_list(path)


def load_list(path: Path) -> list[dict]:
    """Load and validate a JSON list file."""
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, list) or not all(isinstance(row, dict) for row in value):
        raise InvalidListFormat(path.name)
    return value


def fetch_page(url: str, origin: str) -> tuple[BeautifulSoup, str]:
    data, final_url = fetch_html(
        url,
        user_agent="GushiLifeDigest/1.0 (public notices)",
        timeout=(5, 10),
        max_bytes=2_000_000,
    )
    final = urlsplit(final_url)
    if final.netloc.lower() != origin:
        raise FetchError("The page redirected to a different host")
    if final.scheme != "https":
        raise FetchError("The page redirected to an insecure scheme")
    return BeautifulSoup(data, "html.parser"), final_url


def publication_date(page: BeautifulSoup, selector: str | None) -> date | None:
    stamp = page.select_one(selector) if selector else page
    if not stamp:
        return None
    value = stamp.get("datetime") or stamp.get("content") or stamp.get_text(" ", strip=True)
    return parse_date(value)


def article_text(article: BeautifulSoup, article_url: str, source: dict, origin: str) -> str:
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


def fetch_listing(source: dict) -> tuple[str, str, str, list]:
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
                time.sleep(2)
                page, final_url = fetch_page(base_url, origin)
            if links := page.select(source["link_selector"]):
                return base_url, final_url, origin, links
            raise ValueError("The feed link selector did not match any links")
        except (requests.RequestException, ValueError) as error:
            last_error = error
    raise last_error


def _fetch_entry(
    entry: dict, source: dict, origin: str, cutoff: date, today: date
) -> tuple[dict | None, EntryOutcome]:
    published = entry.pop("date")
    article = None
    if source.get("article_selector") or source.get("date_selector"):
        try:
            article, _ = fetch_page(entry["url"], origin)
        except (requests.RequestException, ValueError):
            entry["detail"] = "article_unavailable"
    if article is not None and source.get("date_selector"):
        published = publication_date(article, source["date_selector"]) or published
    if source.get("date_selector") or source.get("date_in_listing"):
        if published is None:
            return None, EntryOutcome.UNVERIFIED
        if not cutoff <= published <= today:
            return None, EntryOutcome.STALE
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
    return entry, EntryOutcome.OK


def discover(source: dict, today: date) -> DiscoveryResult:
    base_url, final_url, origin, links = fetch_listing(source)
    listing_date = source.get("date_in_listing")
    regions = source.get("region", ["固始"])
    cutoff = today - timedelta(days=source.get("recent_days", 7) - 1)
    matches: dict[str, dict] = {}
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
    entries: list[dict] = []
    unverified_dates = 0
    candidates = list(matches.values())[:12]
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {
            pool.submit(
                _fetch_entry,
                dict(entry),
                source,
                origin,
                cutoff,
                today,
            ): entry
            for entry in candidates
        }
        for future in as_completed(futures):
            try:
                result, outcome = future.result()
            except Exception:
                result, outcome = None, EntryOutcome.UNVERIFIED
            if outcome is EntryOutcome.STALE:
                stale_entries += 1
            elif outcome is EntryOutcome.UNVERIFIED:
                unverified_dates += 1
            elif result is not None:
                entries.append(result)
    return DiscoveryResult(len(links), entries, unverified_dates, stale_entries)


def collect(sources: list[dict], today: date) -> tuple[list[SourceCheck], list[dict]]:
    checks = []
    leads = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        pending = [pool.submit(discover, source, today) for source in sources]
        for source, result in zip(sources, pending):
            try:
                found = result.result()
                status = f"Fetched · {found.scanned} links · {len(found.entries)} leads"
                if found.unverified_dates or found.stale_entries:
                    status += (
                        f" · {found.unverified_dates} unverified dates"
                        f" · {found.stale_entries} outside the date range"
                    )
                checks.append(SourceCheck(source["name"], status, len(found.entries), False))
                for match in found.entries:
                    leads.append(
                        {
                            **match,
                            "feed": source["name"],
                            "source": match.get("publisher") or source["name"],
                        }
                    )
            except (requests.RequestException, KeyError, ValueError, TypeError, OSError) as error:
                http = getattr(error, "response", None)
                reason = f"HTTP {http.status_code}" if http is not None else type(error).__name__
                checks.append(
                    SourceCheck(
                        source.get("name", "Unnamed feed"),
                        f"Fetch failed · {reason}",
                        0,
                        True,
                    )
                )
    return checks, leads


__all__ = [
    "SourceCheck",
    "load_list",
    "load_sources",
    "fetch_page",
    "publication_date",
    "article_text",
    "fetch_listing",
    "discover",
    "collect",
]
