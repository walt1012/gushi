"""Search public sources with Qianfan. Keep snippets separate from article text."""

import ipaddress
import json
import re
import socket
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from time import monotonic, sleep
from typing import Any
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup

ENDPOINT = "https://qianfan.baidubce.com/v2/ai_search/web_search"
SITES = {"wechat": "mp.weixin.qq.com", "douyin": "douyin.com"}
QUERIES = json.loads(Path(__file__).with_name("search_queries.json").read_text(encoding="utf-8"))
MAX_CALLS = 23
MAX_SECONDS = 180
LOCAL = re.compile(r"固始")
NOISE = re.compile(
    r"报废车回收|上门修车|汽车送油|代开发票|加微[信号]|代金券|县长办公会|主持召开|理论学习|县委常委会|动员部署会|政府采购意向|人民政府门户网站"
)
USER_AGENT = "GushiLifeDigest/1.0 (https://github.com/walt1012/gushi)"
MIN_PARAGRAPH_LEN = 14


def clean(value):
    return " ".join(value.split()) if isinstance(value, str) else ""


def public_url(raw):
    """Accept only HTTPS web links with ordinary DNS names and no credentials."""
    try:
        url = re.sub(r"^http://", "https://", clean(raw)).split("#", 1)[0]
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or parsed.netloc.lower() != parsed.hostname
            or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", parsed.hostname or "")
            or re.search(r'[\s<>"\\]', url)
        ):
            return ""
        return url
    except ValueError:
        return ""


def channel_for(host):
    for name, site in SITES.items():
        if host == site or host.endswith("." + site):
            return name
    return "web"


class Search:
    def __init__(self, key: str) -> None:
        self.key = key
        self.started = monotonic()
        self.calls = 0
        self.failures = 0
        self.stopped = not key
        self.stats: dict[str, Counter] = {}
        self.session = requests.Session()

    def query(self, channel: str, query: str) -> list[dict[str, Any]]:
        stats = self.stats.setdefault(channel, Counter())
        if self.stopped or self.calls >= MAX_CALLS or monotonic() - self.started >= MAX_SECONDS:
            return []
        payload = {
            "messages": [{"role": "user", "content": query}],
            "search_source": "baidu_search_v2",
            "edition": "standard",
            "resource_type_filter": [{"type": "web", "top_k": 20}],
        }
        if channel != "history":
            payload["search_recency_filter"] = "week"
        if channel in SITES:
            payload["search_filter"] = {"match": {"site": [SITES[channel]]}}
        if self.calls:
            sleep(0.4)
        self.calls += 1
        stats["calls"] += 1
        try:
            response = self.session.post(
                ENDPOINT,
                json=payload,
                headers={"Authorization": f"Bearer {self.key}"},
                allow_redirects=False,
                timeout=(5, 16),
            )
            if response.status_code in (401, 403, 429):
                self.stopped = True
            response.raise_for_status()
            data = response.json()
            if (
                not isinstance(data, dict)
                or data.get("error_code")
                or not isinstance(data.get("references", []), list)
            ):
                raise ValueError("Search API error")
            results = []
            for ref in data.get("references", []):
                if not isinstance(ref, dict) or not (url := public_url(ref.get("url"))):
                    continue
                host = urlsplit(url).hostname
                if channel in SITES and channel_for(host) != channel:
                    continue
                results.append(
                    {
                        "url": url,
                        "host": host,
                        "source": clean(ref.get("website")) or host,
                        "title": clean(ref.get("title"))[:140],
                        "text": clean(ref.get("snippet") or ref.get("content")),
                        "published_on": clean(ref.get("date"))[:10],
                    }
                )
            stats["hits"] += len(results)
            self.failures = 0
            return results
        except (requests.RequestException, ValueError) as error:
            self.failures += 1
            stats["errors"] += 1
            self.stopped |= self.failures >= 3
            response = getattr(error, "response", None)
            code = getattr(response, "status_code", None) if response else None
            body = ""
            if response is not None:
                try:
                    body = response.text[:400]
                except Exception:
                    body = "<unreadable>"
            elapsed = monotonic() - self.started
            print(
                f"Qianfan {channel} request failed "
                f"(code={code}, type={type(error).__name__}, elapsed={elapsed:.1f}s). body={body!r}"
            )
            return []

    def reports(self) -> list[tuple[str, str]]:
        return [
            (f"Qianfan {k}", f"{c['calls']} queries · {c['hits']} hits · {c['errors']} errors")
            for k, c in self.stats.items()
        ]


class FallbackSearch:
    """Wrap a primary Search with an optional fallback search provider.

    Queries go to the primary first. If the primary returns no results and
    is stopped (auth/quota failure), the fallback provider is tried.
    """

    def __init__(self, primary: Search, fallback: Any = None) -> None:
        self.primary = primary
        self.fallback = fallback
        self.session = primary.session

    def query(self, channel: str, query: str) -> list[dict[str, Any]]:
        results = self.primary.query(channel, query)
        if results:
            return results
        if self.fallback is not None and not self.primary.stopped:
            return []
        if self.fallback is not None:
            return self.fallback.query(channel, query)
        return []

    def reports(self) -> list[tuple[str, str]]:
        reports = self.primary.reports()
        if self.fallback is not None:
            reports.extend(self.fallback.reports())
        return reports


def news_queries(day: date):
    rotation = QUERIES["rotate"]
    for i in range(max(len(QUERIES[k]) for k in ("web", *SITES))):
        for channel in ("web", *SITES):
            if i < len(QUERIES[channel]):
                yield channel, QUERIES[channel][i]
    for i in range(2):
        yield "web", rotation[(day.toordinal() * 2 + i) % len(rotation)]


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


def grams(text: str, n: int = 5) -> set[str]:
    text = re.sub(r"\W+", "", text)
    return {text[i : i + n] for i in range(len(text) - n + 1)}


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


def find_news(search: Search, day: date) -> list[dict[str, Any]]:
    records = {}

    def add_results(results):
        for row in results:
            try:
                posted = date.fromisoformat(row["published_on"])
            except ValueError:
                continue
            title, text, host = row["title"], row["text"], row["host"]
            if (
                not day - timedelta(days=6) <= posted <= day
                or not title
                or not LOCAL.search(title + text)
            ):
                continue
            if (
                NOISE.search(title)
                or title in {"固始县", "固始县人民政府"}
                or "baike." in host
                or urlsplit(row["url"]).path in ("", "/")
                or len(text) < 30
            ):
                continue
            channel_name = channel_for(host)
            if channel_name == "wechat":
                row["source"] = "微信公众号"
            elif channel_name == "douyin":
                row["source"] = "抖音"
            elif row["source"] == "无":
                row["source"] = host
            row.update(
                channel=channel_name, feed="Qianfan " + channel_name, detail="search_snippet"
            )
            records.setdefault(row["url"], row)

    for channel, query in news_queries(day):
        add_results(search.query(channel, query))
    # A social post can point to a report elsewhere. Only that readable report
    # can enter the draft when the original post cannot be checked.
    for platform in ("wechat", "douyin"):
        leads = [r for r in records.values() if r["channel"] == platform and len(r["text"]) >= 80]
        if not leads:
            continue
        best = max(leads, key=lambda r: (r["published_on"], len(r["text"])))
        topic = re.sub(r"[#@].*| - 抖音$", "", best["title"])[:26]
        if len(topic) >= 5:
            add_results(search.query("web", f"固始 {topic}"))
    rows = sorted(records.values(), key=lambda r: r["published_on"], reverse=True)
    # Bound network use even if the provider returns hundreds of results.
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(read_report, [r for r in rows if r["channel"] != "douyin"][:54]))
    return rows
