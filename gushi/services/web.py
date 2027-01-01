"""Shared HTML fetching with public-host and same-host redirect checks."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import requests

from gushi.config import USER_AGENT
from gushi.utils import public_url


class FetchError(ValueError):
    """Raised when a page cannot be fetched safely."""


def _ensure_public_host(url: str) -> None:
    host = urlsplit(url).hostname
    if not host:
        raise FetchError("missing host")
    try:
        records = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as error:
        raise FetchError("DNS lookup failed") from error
    if not records or any(not ipaddress.ip_address(r[4][0]).is_global for r in records):
        raise FetchError("non-public host")


def fetch_html(
    url: str,
    *,
    session: requests.Session | None = None,
    user_agent: str = USER_AGENT,
    timeout: tuple[float, float] = (3, 5),
    max_bytes: int = 1_800_000,
    max_redirects: int = 3,
) -> tuple[bytes, str]:
    """Fetch HTML bytes, following only same-host HTTPS redirects."""
    if not public_url(url):
        raise FetchError("invalid URL")
    _ensure_public_host(url)
    owns_session = session is None
    http_session = session or requests.Session()
    try:
        current = url
        origin = urlsplit(url).hostname
        for _ in range(max_redirects + 1):
            with http_session.get(
                current,
                headers={"User-Agent": user_agent},
                allow_redirects=False,
                stream=True,
                timeout=timeout,
            ) as response:
                if response.status_code in {301, 302, 303, 307, 308} and (
                    location := response.headers.get("Location")
                ):
                    target = urljoin(current, location)
                    if urlsplit(target).hostname != origin or not public_url(target):
                        raise FetchError("redirect left the original host")
                    current = target
                    continue
                if response.status_code != 200:
                    response.raise_for_status()
                    raise FetchError(f"HTTP {response.status_code}")
                content_type = response.headers.get("Content-Type", "")
                if content_type and "html" not in content_type.lower():
                    raise FetchError(f"unexpected content type: {content_type}")
                data = bytearray()
                for chunk in response.iter_content(65536):
                    data.extend(chunk)
                    if len(data) > max_bytes:
                        raise FetchError("page exceeds size limit")
                return bytes(data), response.url
        raise FetchError("too many redirects")
    finally:
        if owns_session:
            http_session.close()


__all__ = ["FetchError", "fetch_html"]
