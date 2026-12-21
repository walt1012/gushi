"""Search public sources with Qianfan. Keep snippets separate from article text."""

import ipaddress
import json
import re
import socket
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from time import monotonic
from typing import Any
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup

from gushi.search.base import (
    MAX_CALLS,
    MAX_SECONDS,
    SITES,
    USER_AGENT,
    BaseSearch,
    clean,
    public_url,
)
from gushi.utils import ActivityTimeout, channel_for, grams, post_with_activity

ENDPOINT = "https://qianfan.baidubce.com/v2/ai_search/web_search"
QUERIES = json.loads(Path(__file__).with_name("search_queries.json").read_text(encoding="utf-8"))
LOCAL = re.compile(r"固始")
NOISE = re.compile(
    r"报废车回收|上门修车|汽车送油|代开发票|加微[信号]|代金券|县长办公会|主持召开|理论学习|县委常委会|动员部署会|政府采购意向|人民政府门户网站"
)
MIN_PARAGRAPH_LEN = 14


class Search(BaseSearch):
    """Qianfan web search provider using the official AI Search API."""

    ENDPOINT = ENDPOINT
    PROVIDER_NAME = "Qianfan"
    MODELS = ()
    CONNECT_TIMEOUT = 5

    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.stats: dict[str, Counter] = {}

    def query(self, channel: str, query: str) -> list[dict[str, Any]]:
        # Enforce per-endpoint RPM quota before issuing any request.
        self._rate_limiter_acquire()
        stats = self.stats.setdefault(channel, Counter())
        if self.stopped or self.calls >= MAX_CALLS or monotonic() - self.started >= MAX_SECONDS:
            return []
        self.calls += 1
        stats["calls"] += 1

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

        started = monotonic()
        try:
            response = post_with_activity(
                self.session,
                self.ENDPOINT,
                json=payload,
                headers={"Authorization": f"Bearer {self.key}"},
                allow_redirects=False,
                max_total=120.0,
                idle_timeout=10.0,
                connect_timeout=self.CONNECT_TIMEOUT,
            )
            status_code = getattr(response, "status_code", 0)
            try:
                status_code = int(status_code)
            except (TypeError, ValueError):
                status_code = 0
            if status_code == 429:
                retry_after = response.headers.get("Retry-After", "")
                self._rate_limiter_record(success=False, retry_after=retry_after)
                self.stopped = True
                self.failures += 1
                stats["errors"] += 1
                elapsed = monotonic() - started
                self._log_error(
                    channel, Exception("429 rate limited"), elapsed, response.text[:200]
                )
                return []
            if status_code in (401, 403):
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
            self._rate_limiter_record(success=True)
            elapsed = monotonic() - started
            self._log_info(channel, f"{len(results)} hits", elapsed)
            return results
        except ActivityTimeout:
            self.failures += 1
            stats["errors"] += 1
            self.stopped |= self.failures >= self.TIMEOUT_FAILURE_THRESHOLD
            elapsed = monotonic() - started
            self._log_timeout(channel, self.failures)
            self._rate_limiter_record(success=False)
            return []
        except requests.Timeout:
            self.failures += 1
            stats["errors"] += 1
            self.stopped |= self.failures >= self.TIMEOUT_FAILURE_THRESHOLD
            elapsed = monotonic() - started
            self._log_timeout(channel, self.failures)
            self._rate_limiter_record(success=False)
            return []
        except (requests.RequestException, ValueError) as error:
            self.failures += 1
            stats["errors"] += 1
            self.stopped |= self.failures >= self.TIMEOUT_FAILURE_THRESHOLD
            elapsed = monotonic() - started
            response = getattr(error, "response", None)
            body = ""
            if response is not None:
                try:
                    body = response.text[:400]
                except Exception:
                    body = "<unreadable>"
            self._log_error(channel, error, elapsed, body)
            self._rate_limiter_record(success=False)
            return []

    def reports(self) -> list[tuple[str, str]]:
        return [
            (
                f"{self.PROVIDER_NAME} {k}",
                f"{c['calls']} queries · {c['hits']} hits · {c['errors']} errors",
            )
            for k, c in self.stats.items()
        ]


def news_queries(day: date):
    for channel in ("web", *SITES):
        if queries := [query.strip() for query in QUERIES[channel] if query.strip()]:
            yield channel, " OR ".join(dict.fromkeys(queries))

    rotation = QUERIES["rotate"]
    first = (day.toordinal() * 2) % len(rotation)
    second = (first + 1) % len(rotation)
    yield "web", " OR ".join(dict.fromkeys((rotation[first], rotation[second])))


def article_body(url: str, session: requests.Session | None = None) -> str:
    """Fetch public HTML only. Never send API credentials or follow arbitrary redirects."""
    if not public_url(url):
        return ""
    try:
        host = urlsplit(url).hostname
        # Use per-call timeout instead of modifying global socket default timeout.
        # socket.getdefaulttimeout/setdefaulttimeout are process-global and not
        # thread-safe when multiple threads call article_body concurrently.
        records = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        if not records or any(not ipaddress.ip_address(r[4][0]).is_global for r in records):
            return ""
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
                    return ""
                data = bytearray()
                for chunk in response.iter_content(32768):
                    data.extend(chunk)
                    if len(data) > 1800000:
                        return ""
        finally:
            if session is None:
                http_session.close()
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


def read_report(row: dict[str, Any], session: requests.Session | None = None) -> None:
    if row["channel"] == "douyin":
        return
    text = article_body(row["url"], session)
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
    # Flush any buffered failed queries to Kilo via a single merged LLM call.
    # This saves free-tier quota vs. one Kilo call per failed Qianfan query.
    if hasattr(search, "flush_merged"):
        merged_results = search.flush_merged()
        add_results(merged_results)
    # A social post can point to a report elsewhere. Only that readable report
    # can enter the draft when the original post cannot be checked.
    # 社交媒体跟进：把 wechat/douyin 的跟进主题合并为一次 web 查询，节省一次 API 调用。
    followup_topics = []
    for platform in ("wechat", "douyin"):
        leads = [r for r in records.values() if r["channel"] == platform and len(r["text"]) >= 80]
        if not leads:
            continue
        best = max(leads, key=lambda r: (r["published_on"], len(r["text"])))
        topic = re.sub(r"[#@].*| - 抖音$", "", best["title"])[:26]
        if len(topic) >= 5:
            followup_topics.append(topic)
    if followup_topics:
        combined = " 或 ".join(followup_topics)[:30]
        add_results(search.query("web", f"固始 {combined}"))
        # follow-up 查询若由 FallbackSearch 缓冲，在此再 flush 一次，避免
        # 跟进结果被丢弃而不进入候选池。
        if hasattr(search, "flush_merged"):
            add_results(search.flush_merged())
    rows = sorted(records.values(), key=lambda r: r["published_on"], reverse=True)
    # Bound network use even if the provider returns hundreds of results.
    session = requests.Session()
    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(
                pool.map(
                    lambda r: read_report(r, session),
                    [r for r in rows if r["channel"] != "douyin"][:54],
                )
            )
    finally:
        session.close()
    return rows
