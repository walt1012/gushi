"""WeChat draft proxy service for Render.

Receives POST requests from GitHub Actions, calls the WeChat API from a fixed
egress IP that can be whitelisted, and returns the result.
"""

import json
import logging
import os

import requests
from flask import Flask, jsonify, request

app = Flask(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("wechat-proxy")

WECHAT_API = "https://api.weixin.qq.com/cgi-bin"
PROXY_TOKEN = os.environ.get("WECHAT_PROXY_TOKEN", "")


def _verify_token() -> tuple[bool, tuple]:
    """Verify the proxy token from query parameter or Authorization header.

    Returns (True, None) if valid, or (False, (response, status_code)) if invalid.
    """
    if not PROXY_TOKEN:
        # No token configured: allow all (backward compatible)
        return True, None

    token = request.args.get("token") or request.headers.get("Authorization", "").replace(
        "Bearer ", ""
    )
    if token != PROXY_TOKEN:
        logger.warning("Invalid proxy token from %s", request.remote_addr)
        return False, (jsonify({"errcode": 40101, "errmsg": "invalid proxy token"}), 401)
    return True, None


@app.get("/health")
def health():
    """Health check endpoint for Render wake-up ping-pong."""
    return jsonify({"status": "ok"})


@app.post("/media/upload")
def upload_media():
    """Upload an image to WeChat and return media_id."""
    ok, err = _verify_token()
    if not ok:
        return err

    if "media" not in request.files:
        return jsonify({"errcode": 40002, "errmsg": "media file is required"}), 400

    file = request.files["media"]
    if not file.filename:
        return jsonify({"errcode": 40002, "errmsg": "media file is required"}), 400

    app_id = os.environ.get("WECHAT_APP_ID", "")
    app_secret = os.environ.get("WECHAT_APP_SECRET", "")
    if not app_id or not app_secret:
        logger.error("WECHAT_APP_ID or WECHAT_APP_SECRET not set")
        return jsonify({"errcode": 50001, "errmsg": "server misconfigured"}), 500

    # Get access token
    token_resp = requests.post(
        f"{WECHAT_API}/stable_token",
        json={
            "grant_type": "client_credential",
            "appid": app_id,
            "secret": app_secret,
            "force_refresh": False,
        },
        timeout=30,
    )
    try:
        token_data = token_resp.json()
    except json.JSONDecodeError:
        logger.exception("Failed to parse token response: %s", token_resp.text[:200])
        return jsonify({"errcode": 50002, "errmsg": "token request failed"}), 502

    access_token = token_data.get("access_token")
    if not access_token:
        logger.error("Failed to get access token: %s", token_data)
        return jsonify(
            {"errcode": 50003, "errmsg": "access token missing", "detail": token_data}
        ), 502

    # Upload media
    upload_resp = requests.post(
        f"{WECHAT_API}/media/upload?access_token={access_token}&type=image",
        files={"media": (file.filename, file.stream, file.content_type or "image/jpeg")},
        timeout=60,
    )
    try:
        upload_data = upload_resp.json()
    except json.JSONDecodeError:
        logger.exception("Failed to parse media upload response: %s", upload_resp.text[:200])
        return jsonify({"errcode": 50004, "errmsg": "media upload response failed"}), 502

    media_id = upload_data.get("media_id")
    if not media_id:
        logger.error("Media upload failed: %s", upload_data)
        return jsonify(
            {"errcode": 50005, "errmsg": "media upload failed", "detail": upload_data}
        ), 502

    logger.info("Media uploaded: media_id=%s", media_id)
    return jsonify({"media_id": media_id}), upload_resp.status_code


@app.post("/draft")
def create_draft():
    """Create a WeChat draft from the provided title/content/cover_media_id."""
    ok, err = _verify_token()
    if not ok:
        return err

    data = request.get_json(silent=True) or {}
    title = data.get("title", "")
    content = data.get("content", "")
    cover_media_id = data.get("cover_media_id", "") or ""

    if not title or not content:
        return jsonify({"errcode": 40002, "errmsg": "title and content are required"}), 400

    app_id = os.environ.get("WECHAT_APP_ID", "")
    app_secret = os.environ.get("WECHAT_APP_SECRET", "")
    if not app_id or not app_secret:
        logger.error("WECHAT_APP_ID or WECHAT_APP_SECRET not set")
        return jsonify({"errcode": 50001, "errmsg": "server misconfigured"}), 500

    # 1. Get stable access token
    token_resp = requests.post(
        f"{WECHAT_API}/stable_token",
        json={
            "grant_type": "client_credential",
            "appid": app_id,
            "secret": app_secret,
            "force_refresh": False,
        },
        timeout=30,
    )
    try:
        token_data = token_resp.json()
    except json.JSONDecodeError:
        logger.exception("Failed to parse token response: %s", token_resp.text[:200])
        return jsonify({"errcode": 50002, "errmsg": "token request failed"}), 502

    access_token = token_data.get("access_token")
    if not access_token:
        logger.error("Failed to get access token: %s", token_data)
        return jsonify(
            {"errcode": 50003, "errmsg": "access token missing", "detail": token_data}
        ), 502

    # 2. Create draft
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
    except json.JSONDecodeError:
        logger.exception("Failed to parse draft response: %s", draft_resp.text[:200])
        return jsonify({"errcode": 50004, "errmsg": "draft request failed"}), 502

    logger.info("Draft create result: %s", draft_data)
    return jsonify(draft_data), draft_resp.status_code


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
