"""Safely read public source pages and compare text excerpts."""

import ipaddress
import socket
from typing import Any
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup

from gushi.common.text import clean, grams
from gushi.common.urls import public_url
from gushi.search.base import USER_AGENT
from gushi.search.rules import LOCAL, MIN_PARAGRAPH_LEN


def article_body(url: str) -> str:
    """Fetch public HTML only. Never send API credentials or follow arbitrary redirects."""
    if not public_url(url):
        return ""
    try:
        host = urlsplit(url).hostname
        records = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        if not records or any(not ipaddress.ip_address(r[4][0]).is_global for r in records):
            return ""
        with requests.get(
            url,
            headers={"User-Agent": USER_AGENT},
            allow_redirects=False,
            stream=True,
            timeout=(3, 5),
        ) as response:
            if response.status_code != 200 or "html" not in response.headers.get(
                "Content-Type", ""
            ):
                return ""
            data = bytearray()
            for chunk in response.iter_content(32768):
                data.extend(chunk)
                if len(data) > 1800000:
                    return ""
        page = BeautifulSoup(bytes(data), "html.parser")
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
        return text[:15000]
    except (OSError, requests.RequestException, ValueError, LookupError):
        return ""


def read_report(row: dict[str, Any]) -> None:
    if row["channel"] == "douyin":
        return
    text = article_body(row["url"])
    if len(text) < 70 or not LOCAL.search(text + row["title"]):
        return
    if len(grams(text) & grams(row["text"] + row["title"])) < 10:
        return
    start = max(0, text.find("固始") - 450) if "固始" not in row["title"] else 0
    row["text"] = text[start : start + 2200]
    row["detail"] = "article_read"
