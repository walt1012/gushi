"""URL normalization policies for public links and story identity."""

import re
from urllib.parse import parse_qsl, urlencode, urlsplit

from gushi.common.text import clean


def public_url(raw: str) -> str:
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


def https_url(value: str) -> str:
    value = clean(value)
    parts = urlsplit(value)
    if (
        parts.scheme == "https"
        and parts.hostname
        and parts.username is None
        and not any(char.isspace() for char in value)
    ):
        return value
    return ""


def canonical_url(url: str) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").removeprefix("www.")
    params = []
    for key, value in parse_qsl(parts.query):
        if key.lower().startswith("utm_") or key.lower() in {"fbclid", "gclid", "spm"}:
            continue
        if host == "mp.weixin.qq.com" and key in {
            "scene",
            "from",
            "isappinstalled",
            "clicktime",
            "subscene",
        }:
            continue
        params.append((key, value))
    return host + parts.path.rstrip("/") + "?" + urlencode(sorted(params))
