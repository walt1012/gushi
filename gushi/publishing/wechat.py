"""Create a WeChat draft from a completed digest edition."""

import argparse
import hashlib
import json
from pathlib import Path

from gushi.common.env import get_env
from gushi.publishing.wechat_api import draft_with_title, upload_cover, wechat_post


def create_draft(path: Path) -> None:
    raw = path.read_bytes()
    edition = json.loads(raw)
    if edition["demo"]:
        raise ValueError("Use a live edition for WeChat sync")
    if edition["entries"] == 0:
        print("This edition has no stories to sync.")
        return
    if edition.get("history") is False:
        raise ValueError("Add the On This Day item before syncing this edition")
    app_id = get_env("WECHAT_APP_ID")
    app_secret = get_env("WECHAT_APP_SECRET")
    if not (app_id and app_secret):
        raise ValueError("Set WECHAT_APP_ID and WECHAT_APP_SECRET")
    credentials = {
        "grant_type": "client_credential",
        "appid": app_id,
        "secret": app_secret,
        "force_refresh": False,
    }
    token = wechat_post("stable_token", credentials)["access_token"]
    media_id = draft_with_title(edition["title"], token)
    if media_id:
        print("This edition is already in the WeChat draft box.")
        return
    thumb = upload_cover(path.with_name("cover.jpg"), token)
    article = {
        "article_type": "news",
        "title": edition["title"],
        "content": edition["content"],
        "thumb_media_id": thumb,
    }
    media_id = wechat_post("draft/add", {"articles": [article]}, token).get("media_id")
    if not media_id:
        raise RuntimeError(
            "The draft submission returned no media ID. Check the WeChat draft box before retrying."
        )
    receipt = path.with_name("wechat-draft-receipt.json")
    receipt.write_text(
        json.dumps(
            {
                "app_id": app_id,
                "fingerprint": hashlib.sha256(raw).hexdigest(),
                "cover_media_id": thumb,
                "media_id": media_id,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print("Edition synced to the WeChat draft box.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", type=Path)
    options = parser.parse_args()
    try:
        create_draft(options.edition)
    except (OSError, RuntimeError, KeyError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
