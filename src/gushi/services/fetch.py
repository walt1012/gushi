"""Web page fetching and article body extraction."""

import ipaddress
import re
import socket
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup

from gushi.infra.config import USER_AGENT
from gushi.infra.utils import clean, public_url

MIN_PARAGRAPH_LEN = 14


def _wechat_account(page: BeautifulSoup) -> str:
    """Extract the official account nickname from a WeChat article page."""
    selectors = (
        "#js_name",
        ".rich_media_meta_nickname",
        "#profileBt a",
        "a.rich_media_meta_nickname",
    )
    for selector in selectors:
        node = page.select_one(selector)
        if node:
            account = clean(node.get_text(" ", strip=True))
            if account:
                return account
    for attributes in (
        {"property": "og:article:author"},
        {"name": "author"},
        {"property": "og:site_name"},
    ):
        tag = page.find("meta", attrs=attributes)
        if tag and (account := clean(tag.get("content"))):
            return account
    raw = str(page)
    match = re.search(r'(?:var\s+nickname\s*=|nickname\s*:\s*)\s*["\']([^"\']+)["\']', raw)
    return clean(match.group(1)) if match else ""


def _first_date(value: str) -> str:
    match = re.search(r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})", value or "")
    if not match:
        return ""
    year, month, day = (int(part) for part in match.groups())
    if not (1990 <= year <= 2100 and 1 <= month <= 12 and 1 <= day <= 31):
        return ""
    return f"{year:04d}-{month:02d}-{day:02d}"


def _published_date(page: BeautifulSoup) -> str:
    for attributes in (
        {"property": "article:published_time"},
        {"property": "og:article:published_time"},
        {"name": "publishdate"},
        {"name": "PubDate"},
        {"name": "date"},
    ):
        tag = page.find("meta", attrs=attributes)
        if tag and (date_text := _first_date(str(tag.get("content", "")))):
            return date_text
    for selector in ("#publish_time", ".publish_time", ".rich_media_meta_text"):
        node = page.select_one(selector)
        if node and (date_text := _first_date(node.get_text(" ", strip=True))):
            return date_text
    raw = str(page)
    match = re.search(r'publish_time\s*[:=]\s*["\']([^"\']+)["\']', raw)
    if match and (date_text := _first_date(match.group(1))):
        return date_text
    return ""


def article_page(url: str, session: requests.Session | None = None) -> tuple[str, dict[str, str]]:
    """Fetch public HTML and return (body text, metadata)."""
    if not public_url(url):
        return "", {}
    try:
        host = urlsplit(url).hostname
        # Use per-call timeout instead of modifying global socket default timeout.
        # socket.getdefaulttimeout/setdefaulttimeout are process-global and not
        # thread-safe when multiple threads call article_body concurrently.
        records = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        if not records or any(not ipaddress.ip_address(r[4][0]).is_global for r in records):
            return "", {}
        http_session = session or requests.Session()
        try:
            with http_session.get(
                url,
                headers={"User-Agent": USER_AGENT},
                allow_redirects=False,
                stream=True,
                timeout=(3, 5),
            ) as response:
                if response.status_code != 200 or "html" not in response.headers.get(
                    "Content-Type", ""
                ):
                    return "", {}
                data = bytearray()
                for chunk in response.iter_content(32768):
                    data.extend(chunk)
                    if len(data) > 1800000:
                        return "", {}
        finally:
            if session is None:
                http_session.close()
        page = BeautifulSoup(bytes(data), "html.parser")
        metadata: dict[str, str] = {}
        if host == "mp.weixin.qq.com":
            account = _wechat_account(page)
            if account:
                metadata["account"] = account
        if published_on := _published_date(page):
            metadata["published_on"] = published_on
        for node in page.select("script, style, nav, footer, aside, noscript, form"):
            node.decompose()
        content = page.select_one(
            "#js_content, .article-content, .article_content, #article_content, "
            ".TRS_Editor, #article, #artibody, .post_body, article, .main-content"
        )
        body = content or page
        paragraphs = [clean(p.get_text(" ", strip=True)) for p in body.select("p")]
        text = " ".join(p for p in paragraphs if len(p) >= MIN_PARAGRAPH_LEN)
        if len(text) < 60 and content:
            text = clean(content.get_text(" ", strip=True))
        return text[:15000], metadata
    except (OSError, requests.RequestException, ValueError, LookupError):
        return "", {}


def article_body(url: str, session: requests.Session | None = None) -> str:
    """Fetch public HTML only. Never send API credentials or follow arbitrary redirects."""
    return article_page(url, session)[0]
