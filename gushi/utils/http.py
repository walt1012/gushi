"""Shared HTTP/URL utilities."""

import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit

from gushi.config import PASSAGE_SIMILARITY, SITES, SOURCE_NAMES, WECHAT_GENERIC_SOURCES

BARE_HOST = re.compile(r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def response_status(response: object) -> int:
    """Return an HTTP status code as int, tolerating mock or non-standard responses."""
    try:
        return int(getattr(response, "status_code", 0))
    except (TypeError, ValueError):
        return 0


def clean(value: str | None) -> str:
    """Normalize whitespace in a string."""
    return " ".join(value.split()) if isinstance(value, str) else ""


def public_url(raw: str | None) -> str:
    """Accept only HTTPS web links with ordinary DNS names and no credentials."""
    try:
        url = re.sub(r"^http://", "https://", clean(raw)).split("#", 1)[0]
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or parsed.netloc.lower() != parsed.hostname
            or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", parsed.hostname or "")
            or re.search(r'[\s<>\\"]', url)
        ):
            return ""
        return url
    except ValueError:
        return ""


WECHAT_IDENTITY_PARAMS = {"__biz", "mid", "idx", "sn"}
WECHAT_TRACKING_PARAMS = {
    "scene",
    "from",
    "isappinstalled",
    "clicktime",
    "subscene",
    "token",
    "lang",
    "chksm",
    "key",
    "pass_ticket",
    "exportkey",
    "poc_token",
    "srcid",
    "sharer_sharetime",
    "sharer_shareid",
}


def canonical_url(url: str) -> str:
    """Normalize URL for deduplication: remove tracking params, www prefix."""
    parts = urlsplit(url)
    host = (parts.hostname or "").removeprefix("www.")
    query = parse_qsl(parts.query)
    if host == "mp.weixin.qq.com" and any(key in WECHAT_IDENTITY_PARAMS for key, _ in query):
        params = [(key, value) for key, value in query if key in WECHAT_IDENTITY_PARAMS]
    else:
        params = []
        for key, value in query:
            if key.lower().startswith("utm_") or key.lower() in {"fbclid", "gclid", "spm"}:
                continue
            if host == "mp.weixin.qq.com" and key in WECHAT_TRACKING_PARAMS:
                continue
            params.append((key, value))
    return host + parts.path.rstrip("/") + "?" + urlencode(sorted(params))


def channel_for(host: str) -> str:
    """Determine channel from hostname."""
    for name, site in SITES.items():
        if host == site or host.endswith("." + site):
            return name
    return "web"


def site_name(host: str) -> str:
    """Resolve a Chinese display name for a host, falling back to the host itself."""
    host = (host or "").lower().removeprefix("www.")
    best = ""
    label = ""
    for domain, name in SOURCE_NAMES.items():
        if (host == domain or host.endswith("." + domain)) and len(domain) > len(best):
            best, label = domain, name
    if label:
        return label
    if host.endswith(".gov.cn") or host == "gov.cn":
        return "政府网站"
    if host.endswith(".edu.cn"):
        return "高校网站"
    return host


def normalize_lead_source(lead: dict) -> dict:
    """Derive consistent host/channel/source/feed/detail fields on a lead."""
    host = lead.get("host") or (urlsplit(lead.get("url", "")).hostname or "")
    channel = lead.get("channel") or channel_for(host)
    source = clean(lead.get("source"))
    if source == "无" or BARE_HOST.fullmatch(source):
        source = ""
    if source == host or source in WECHAT_GENERIC_SOURCES:
        source = ""
    mapped = site_name(host)
    if channel == "wechat":
        lead["source"] = source
    else:
        source = source or mapped
        if mapped != host and source.startswith(mapped):
            source = mapped
        lead["source"] = source or mapped
    lead["host"] = host
    lead["channel"] = channel
    lead["feed"] = lead.get("feed") or f"搜索 {channel}"
    lead["detail"] = lead.get("detail") or "search_snippet"
    return lead


def strip_code_fences(content: str | None) -> str:
    """Remove surrounding Markdown code fences from model output."""
    if content is None:
        return ""
    text = content.strip()
    if not text.startswith("```"):
        return text
    lines = text.splitlines()
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines).strip()


def normalized(text: str) -> str:
    """Normalize text for comparison."""
    return re.sub(r"\W+", "", unicodedata.normalize("NFKC", text)).casefold()


def title_key(title: str) -> str:
    """Generate normalized title key for story history deduplication."""
    return re.sub(r"^(?:固始县?|县)", "", normalized(title))


def story_title_key(title: str) -> str:
    """Generate normalized title key for candidate/draft deduplication (uses local_headline)."""
    return re.sub(r"[^\w]+", "", local_headline(title)).casefold()


def local_headline(value: str) -> str:
    """Remove a redundant county label while keeping local proper names."""
    original = clean(value)
    title = re.sub(r"^(?:【固始县?】|固始县?\s*[：:·｜|—])\s*", "", original)
    title = re.sub(
        r"(^|[，、；]\s*)固始(?=县(?:委|人大|政协|人民政府|政府|人民医院|中医院|妇幼保健院|公安局|总工会|城|内|域)|农行)",
        r"\1",
        title,
    )
    title = re.sub(
        r"^固始(?:县(?![籍界外与和])|(?=拟|将|城区|全县|今天|明天|昨日|今早|\s))",
        "",
        title,
    )
    return title.strip() or original


def grams(text: str, n: int = 5) -> set[str]:
    """Generate n-grams for text similarity comparison."""
    text = re.sub(r"\W+", "", text)
    return {text[i : i + n] for i in range(len(text) - n + 1)}


def is_similar_passage(
    words: set[str], other: set[str], threshold: float = PASSAGE_SIMILARITY
) -> bool:
    """True when the shorter n-gram set is covered by the other above ``threshold``."""
    if not words or not other:
        return False
    return len(words & other) >= threshold * min(len(words), len(other))
