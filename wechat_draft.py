"""Create a WeChat public-account draft from one finished edition."""

import argparse
import hashlib
import json
import os
from pathlib import Path

import requests


API = "https://api.weixin.qq.com/cgi-bin"


def wechat_post(endpoint, data, token=None):
    try:
        response = requests.post(
            f"{API}/{endpoint}",
            params={"access_token": token} if token else None,
            data=json.dumps(data, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json; charset=utf-8"},
            timeout=(5, 20),
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError("Unexpected response format")
    except (requests.RequestException, ValueError) as error:
        raise RuntimeError(
            f"{endpoint} returned an invalid response. "
            "Check the WeChat dashboard before retrying a draft submission."
        ) from error
    if payload.get("errcode", 0) != 0:
        raise RuntimeError(f"{endpoint} returned WeChat error {payload['errcode']}")
    return payload


def draft_with_title(title, token):
    offset = 0
    while True:
        page = wechat_post("draft/batchget", {"offset": offset, "count": 20, "no_content": 0}, token)
        drafts = page.get("item") or []
        for draft in drafts:
            if any(article["title"] == title for article in draft["content"]["news_item"]):
                return draft["media_id"]
        offset += len(drafts)
        if not drafts or offset >= page["total_count"]:
            return None


def create_draft(path):
    raw = path.read_bytes()
    edition = json.loads(raw)
    if edition["demo"]:
        raise ValueError("Use a live edition for WeChat sync")
    if edition["entries"] == 0:
        print("This edition has no stories to sync.")
        return
    if edition.get("history") is False:
        raise ValueError("Add the On This Day item before syncing this edition")
    app_id = os.getenv("WECHAT_APP_ID", "").strip()
    app_secret = os.getenv("WECHAT_APP_SECRET", "").strip()
    thumb = os.getenv("WECHAT_THUMB_MEDIA_ID", "").strip()
    if not all((app_id, app_secret, thumb)):
        raise ValueError("Set WECHAT_APP_ID, WECHAT_APP_SECRET, and WECHAT_THUMB_MEDIA_ID")
    credentials = {"grant_type": "client_credential", "appid": app_id,
                   "secret": app_secret, "force_refresh": False}
    token = wechat_post("stable_token", credentials)["access_token"]
    media_id = draft_with_title(edition["title"], token)
    if media_id:
        print("This edition is already in the WeChat draft box.")
        return
    article = {
        "article_type": "news",
        "title": edition["title"],
        "content": edition["content"],
        "thumb_media_id": thumb,
    }
    media_id = wechat_post("draft/add", {"articles": [article]}, token)["media_id"]
    receipt = path.with_name("wechat-draft-receipt.json")
    receipt.write_text(json.dumps({
        "app_id": app_id, "fingerprint": hashlib.sha256(raw).hexdigest(), "media_id": media_id,
    }, indent=2) + "\n", encoding="utf-8")
    print("Edition synced to the WeChat draft box.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", type=Path)
    options = parser.parse_args()
    try:
        create_draft(options.edition)
    except (OSError, RuntimeError, KeyError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
