"""WeChat API client for draft and media operations."""

import logging
import mimetypes
import os
from typing import Any
from urllib.parse import urlsplit

import requests

logger = logging.getLogger("wechat_client")


class WeChatProxyClient:
    """Client for WeChat operations via proxy service."""

    def __init__(self, proxy_url: str, proxy_token: str):
        self.proxy_url = proxy_url.rstrip("/")
        self.proxy_token = proxy_token
        self.base_url = self.proxy_url

    def _make_url(self, endpoint: str) -> str:
        return f"{self.base_url}/{endpoint}"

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
        media_id = result.get("media_id")
        if not media_id:
            logger.warning("Cover upload returned no media_id: %s", result)
            return None
        logger.info("Cover uploaded: media_id=%s", media_id)
        return media_id

    def create_draft(
        self, title: str, content: str, cover_media_id: str | None = None
    ) -> dict[str, Any]:
        """Create a WeChat draft via proxy."""
        payload: dict[str, Any] = {
            "title": title,
            "content": content,
        }
        if cover_media_id:
            payload["cover_media_id"] = cover_media_id
        headers = {"Content-Type": "application/json; charset=utf-8", **self._headers()}
        url = self._make_url("draft")

        response = requests.post(url, json=payload, headers=headers, timeout=120)
        response.raise_for_status()
        result = response.json()

        # Check for WeChat API error in response
        if result.get("errcode", 0) != 0:
            raise RuntimeError(f"WeChat API error {result.get('errcode')}: {result.get('errmsg')}")

        logger.info("Proxy draft result: %s", result)
        return result

    def health_check(self) -> bool:
        """Check if proxy service is healthy."""
        parsed = urlsplit(self.proxy_url)
        health_url = f"{parsed.scheme}://{parsed.netloc}/health"
        try:
            resp = requests.get(health_url, timeout=30)
            return resp.status_code == 200
        except requests.RequestException as exc:
            logger.warning("Proxy health check failed: %s", exc)
            return False
