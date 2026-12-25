"""WeChat API client for draft and media operations."""

import logging
import mimetypes
import os
from typing import Any
from urllib.parse import urlsplit

import requests

logger = logging.getLogger("wechat_client")

WECHAT_API = "https://api.weixin.qq.com/cgi-bin"


class WeChatClient:
    """Client for WeChat API operations."""

    def __init__(self, app_id: str, app_secret: str):
        self.app_id = app_id
        self.app_secret = app_secret
        self._access_token: str | None = None

    def get_access_token(self, force_refresh: bool = False) -> str:
        """Get stable access token from WeChat."""
        if self._access_token and not force_refresh:
            return self._access_token

        token_resp = requests.post(
            f"{WECHAT_API}/stable_token",
            json={
                "grant_type": "client_credential",
                "appid": self.app_id,
                "secret": self.app_secret,
                "force_refresh": force_refresh,
            },
            timeout=30,
        )
        try:
            token_data = token_resp.json()
        except requests.exceptions.JSONDecodeError:
            logger.exception("Failed to parse token response: %s", token_resp.text[:200])
            raise RuntimeError("token request failed") from None

        access_token = token_data.get("access_token")
        if not access_token:
            logger.error("Failed to get access token: %s", token_data)
            raise RuntimeError(f"access token missing: {token_data}")

        self._access_token = access_token
        return access_token

    def upload_media(self, file_path: str, media_type: str = "image") -> str:
        """Upload media file to WeChat and return media_id."""
        access_token = self.get_access_token()

        mime_type = mimetypes.guess_type(file_path)[0] or "application/octet-stream"
        with open(file_path, "rb") as f:
            files = {"media": (os.path.basename(file_path), f, mime_type)}
            upload_resp = requests.post(
                f"{WECHAT_API}/media/upload?access_token={access_token}&type={media_type}",
                files=files,
                timeout=60,
            )

        try:
            upload_data = upload_resp.json()
        except requests.exceptions.JSONDecodeError:
            logger.exception("Failed to parse media upload response: %s", upload_resp.text[:200])
            raise RuntimeError("media upload response failed") from None

        media_id = upload_data.get("media_id")
        if not media_id:
            logger.error("Media upload failed: %s", upload_data)
            raise RuntimeError(f"media upload failed: {upload_data}")

        logger.info("Media uploaded: media_id=%s", media_id)
        return media_id

    def create_draft(self, title: str, content: str, cover_media_id: str = "") -> dict[str, Any]:
        """Create a WeChat draft and return the response."""
        access_token = self.get_access_token()

        article = {
            "article_type": "news",
            "title": title,
            "content": content,
        }
        if cover_media_id:
            article["thumb_media_id"] = cover_media_id

        draft_resp = requests.post(
            f"{WECHAT_API}/draft/add?access_token={access_token}",
            json={"articles": [article]},
            timeout=60,
        )

        try:
            draft_data = draft_resp.json()
        except requests.exceptions.JSONDecodeError:
            logger.exception("Failed to parse draft response: %s", draft_resp.text[:200])
            raise RuntimeError("draft request failed") from None

        logger.info("Draft create result: %s", draft_data)
        return draft_data

    def get_draft_list(
        self, offset: int = 0, count: int = 20, no_content: int = 0
    ) -> dict[str, Any]:
        """Get list of drafts."""
        access_token = self.get_access_token()

        resp = requests.post(
            f"{WECHAT_API}/draft/batchget?access_token={access_token}",
            json={"offset": offset, "count": count, "no_content": no_content},
            timeout=60,
        )

        try:
            return resp.json()
        except requests.exceptions.JSONDecodeError:
            logger.exception("Failed to parse draft list response: %s", resp.text[:200])
            raise RuntimeError("draft list request failed") from None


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
