"""WeChat API client for draft and media operations."""

import mimetypes
import os
import threading
from typing import Any
from urllib.parse import urlsplit

import requests

from gushi.infra.utils.logging import get_logger

logger = get_logger("wechat")


def _ping_health(health_url: str) -> None:
    try:
        requests.get(health_url, timeout=30)
    except requests.RequestException:
        pass


def wake_proxy(proxy_url: str | None = None) -> None:
    """Send a fire-and-forget health request to wake the proxy service."""
    url = proxy_url or os.environ.get("WECHAT_PROXY_URL", "")
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return
    health_url = f"{parsed.scheme}://{parsed.netloc}/health"
    threading.Thread(target=_ping_health, args=(health_url,), daemon=True).start()


class WeChatProxyClient:
    """Client for WeChat operations via proxy service."""

    def __init__(self, proxy_url: str, proxy_token: str):
        self.proxy_url = proxy_url.rstrip("/")
        self.proxy_token = proxy_token

    def _make_url(self, endpoint: str) -> str:
        return f"{self.proxy_url}/{endpoint}"

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.proxy_token}"}

    def upload_media(self, file_path: str) -> str | None:
        """Upload media file via proxy."""
        upload_url = self._make_url("media/upload")

        mime_type = mimetypes.guess_type(file_path)[0] or "image/jpeg"
        with open(file_path, "rb") as f:
            files = {"media": (os.path.basename(file_path), f, mime_type)}
            response = requests.post(upload_url, files=files, headers=self._headers(), timeout=60)

        response.raise_for_status()
        result = response.json()
        if result.get("errcode", 0) != 0:
            raise RuntimeError(
                f"WeChat upload error {result.get('errcode')}: {result.get('errmsg')}"
            )
        return result.get("media_id") or None

    def create_draft(
        self,
        title: str,
        content: str,
        cover_media_id: str | None = None,
        author: str | None = None,
        need_open_comment: bool | None = None,
        only_fans_can_comment: bool | None = None,
    ) -> dict[str, Any]:
        """Create a WeChat draft via proxy."""
        payload: dict[str, Any] = {
            "title": title,
            "content": content,
        }
        if cover_media_id:
            payload["cover_media_id"] = cover_media_id
        if author:
            payload["author"] = author
        if need_open_comment is not None:
            payload["need_open_comment"] = 1 if need_open_comment else 0
        if only_fans_can_comment is not None:
            payload["only_fans_can_comment"] = 1 if only_fans_can_comment else 0
        headers = {"Content-Type": "application/json; charset=utf-8", **self._headers()}
        url = self._make_url("draft")

        response = requests.post(url, json=payload, headers=headers, timeout=120)
        response.raise_for_status()
        result = response.json()

        # Check for WeChat API error in response
        if result.get("errcode", 0) != 0:
            raise RuntimeError(f"WeChat API error {result.get('errcode')}: {result.get('errmsg')}")

        return result

    def health_check(self) -> bool:
        """Check if proxy service is healthy."""
        parsed = urlsplit(self.proxy_url)
        health_url = f"{parsed.scheme}://{parsed.netloc}/health"
        try:
            resp = requests.get(health_url, timeout=30)
        except requests.RequestException as error:
            logger.warning("Proxy health check error: %s", error)
            return False
        if resp.status_code != 200:
            logger.warning("Proxy health check returned HTTP %s", resp.status_code)
            return False
        return True
