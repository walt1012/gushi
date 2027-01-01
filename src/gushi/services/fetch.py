"""Web page fetching and article body extraction."""

import ipaddress
import re
import socket
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from gushi.infra.config import USER_AGENT
from gushi.infra.utils import clean, public_url

MIN_PARAGRAPH_LEN = 14


WECHAT_PLATFORM_NAMES = {"微信", "微信公众平台", "微信公众号", "腾讯网", "腾讯"}


def _wechat_account(page: BeautifulSoup) -> str:
    """Extract the official account nickname from a WeChat article page."""
    selectors = (
        "#js_name",
        ".rich_media_meta_nickname",
        "#profileBt a",
        "a.rich_media_meta_nickname",
        "#js_profile_qrcode .profile_nickname",
        ".wx_follow_nickname",
        ".profile_nickname",
    )
    for selector in selectors:
        node = page.select_one(selector)
        if node:
            account = clean(node.get_text(" ", strip=True))
            if account and account not in WECHAT_PLATFORM_NAMES:
                return account
    for attributes in (
        {"property": "og:article:author"},
        {"name": "author"},
    ):
        tag = page.find("meta", attrs=attributes)
        account = clean(tag.get("content")) if tag else ""
        if account and account not in WECHAT_PLATFORM_NAMES:
            return account
    raw = str(page)
    for pattern in (
        r'var\s+nickname\s*=\s*htmlDecode\(\s*["\']([^"\']+)["\']\s*\)',
        r'(?:var\s+nickname\s*=|nickname\s*:|nick_name\s*:)\s*["\']([^"\']+)["\']',
    ):
        match = re.search(pattern, raw)
        if match:
            account = clean(match.group(1))
            if account and account not in WECHAT_PLATFORM_NAMES:
                return account
    return ""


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


WECHAT_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Mobile/15E148 MicroMessenger/8.0.47 NetType/WIFI Language/zh_CN"
)


def _download(url: str, http_session: requests.Session, user_agent: str) -> bytes:
    """Download HTML, following only same-host HTTPS redirects (e.g. WeChat)."""
    current = url
    origin = urlsplit(url).hostname
    for _ in range(3):
        with http_session.get(
            current,
            headers={"User-Agent": user_agent},
            allow_redirects=False,
            stream=True,
            timeout=(3, 5),
        ) as response:
            if response.status_code in {301, 302, 303, 307, 308} and (
                location := response.headers.get("Location")
            ):
                target = urljoin(current, location)
                if urlsplit(target).hostname != origin or not public_url(target):
                    return b""
                current = target
                continue
            if response.status_code != 200 or "html" not in response.headers.get(
                "Content-Type", ""
            ):
                return b""
            data = bytearray()
            for chunk in response.iter_content(32768):
                data.extend(chunk)
                if len(data) > 1800000:
                    break
            return bytes(data)
    return b""


IMAGE_KEYWORDS = (
    "logo",
    "icon",
    "avatar",
    "placeholder",
    "spacer",
    "blank",
    "qrcode",
    "emoji",
    "sprite",
    "loading",
    "nothing",
    "noimage",
    "no-image",
    "default",
    "empty",
)
IMAGE_CHROME_KEYWORDS = (
    "nav",
    "menu",
    "footer",
    "header",
    "sidebar",
    "swiper",
    "carousel",
    "banner",
    "recommend",
    "related",
    "share",
    "widget",
)
IMAGE_CONTENT_SELECTOR = (
    "#js_content, .article-content, .article_content, #article_content, "
    ".TRS_Editor, #article, #artibody, .post_body, article, .main-content"
)


def _is_placeholder_image(tag: BeautifulSoup) -> bool:
    values = [
        str(tag.get(attribute, "")) for attribute in ("src", "data-src", "class", "alt", "id")
    ]
    hint = " ".join(values).lower()
    if any(keyword in hint for keyword in IMAGE_KEYWORDS):
        return True
    for attribute in ("width", "height"):
        value = str(tag.get(attribute, "")).strip()
        if value.isdigit() and int(value) < 200:
            return True
    return False


def _in_chrome(tag: BeautifulSoup) -> bool:
    """True when an image sits in site navigation, carousels, or other chrome."""
    for parent in tag.parents:
        name = getattr(parent, "name", "")
        if name in {"header", "nav", "footer", "aside"}:
            return True
        classes = " ".join(parent.get("class", [])) if hasattr(parent, "get") else ""
        marker = f"{parent.get('id', '') if hasattr(parent, 'get') else ''} {classes}".lower()
        if any(keyword in marker for keyword in IMAGE_CHROME_KEYWORDS):
            return True
    return False


def _page_images(page: BeautifulSoup, base_url: str) -> list[str]:
    images: list[str] = []

    for tag in page.find_all("meta"):
        key = (tag.get("property") or tag.get("name") or "").lower()
        if key in {"og:image", "twitter:image", "twitter:image:src"}:
            raw = tag.get("content", "")
            if raw and (image := public_url(urljoin(base_url, raw))):
                images.append(image)

    content = page.select_one(IMAGE_CONTENT_SELECTOR) or page
    for tag in content.find_all("img"):
        if _is_placeholder_image(tag) or _in_chrome(tag):
            continue
        for attribute in ("data-src", "data-original", "data-lazy-src", "src"):
            raw = tag.get(attribute)
            if raw and (image := public_url(urljoin(base_url, raw))):
                images.append(image)

    return list(dict.fromkeys(images))


def _page_site(page: BeautifulSoup) -> str:
    for attributes in (
        {"property": "og:site_name"},
        {"name": "SiteName"},
        {"name": "site_name"},
        {"name": "publisher"},
    ):
        tag = page.find("meta", attrs=attributes)
        name = clean(tag.get("content")) if tag else ""
        if name and re.search(r"[\u4e00-\u9fff]", name):
            return name
    return ""


def article_page(
    url: str, session: requests.Session | None = None
) -> tuple[str, dict[str, object]]:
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
            data = _download(url, http_session, USER_AGENT)
            page = BeautifulSoup(data, "html.parser") if data else None
            metadata: dict[str, object] = {}
            if host == "mp.weixin.qq.com":
                account = _wechat_account(page) if page else ""
                if not account:
                    retry = _download(url, http_session, WECHAT_UA)
                    if retry:
                        page = BeautifulSoup(retry, "html.parser")
                        account = _wechat_account(page)
                if account:
                    metadata["account"] = account
            elif page and (site := _page_site(page)):
                metadata["site"] = site
        finally:
            if session is None:
                http_session.close()
        if page is None:
            return "", {}
        if published_on := _published_date(page):
            metadata["published_on"] = published_on
        images = _page_images(page, url)
        if images:
            metadata["images"] = images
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
