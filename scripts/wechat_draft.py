#!/usr/bin/env python3
"""Create a WeChat public-account draft from one finished edition.

Supports two modes:

* ``direct`` (default) -- call the WeChat API directly from GitHub Actions.
  Works when the runner egress IP is whitelisted by WeChat.
* ``proxy`` -- POST title/content to a Render webhook, which calls the WeChat
  API from a fixed IP that can be whitelisted.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from gushi.infra.utils.env import get_env
from gushi.infra.utils.logging import get_logger
from gushi.infra.utils.wechat import WeChatClient, WeChatProxyClient

logger = get_logger("wechat_draft")


def create_draft(
    path: Path,
    mode: str = "direct",
    proxy_url: str | None = None,
    proxy_token: str | None = None,
) -> None:
    raw = path.read_bytes()
    edition = json.loads(raw)
    if edition.get("demo"):
        raise ValueError("Use a live edition for WeChat sync")
    if edition.get("entries", 0) == 0:
        print("This edition has no stories to sync.")
        return
    if edition.get("history") is False:
        raise ValueError("Add the On This Day item before syncing this edition")

    if mode == "proxy":
        if not (proxy_url and proxy_token):
            raise ValueError("WECHAT_PROXY_URL and WECHAT_PROXY_TOKEN are required for proxy mode")

        client = WeChatProxyClient(proxy_url, proxy_token)

        # Wake up the proxy service before sending the draft
        if not client.health_check():
            logger.warning("Proxy health check failed, proceeding anyway")

        # Upload cover image if available (required for WeChat draft)
        cover_path = path.with_name("cover.jpg")
        cover_media_id = ""
        if cover_path.exists():
            cover_media_id = client.upload_media(cover_path) or ""

        result = client.create_draft(
            edition["title"],
            edition["content"],
            cover_media_id=cover_media_id,
        )
        _save_receipt(path, raw, result, cover_media_id, "proxy")
        logger.info("Edition synced to the WeChat draft box via proxy.")
        return

    # Direct mode: call WeChat API from this runner.
    app_id = get_env("WECHAT_APP_ID")
    app_secret = get_env("WECHAT_APP_SECRET")
    if not (app_id and app_secret):
        raise ValueError("Set WECHAT_APP_ID and WECHAT_APP_SECRET for direct mode")

    client = WeChatClient(app_id, app_secret)

    # Check if edition already exists in draft box
    media_id = _find_existing_draft(client, edition["title"])
    if media_id:
        logger.info("This edition is already in the WeChat draft box.")
        return

    # Upload cover image
    thumb = client.upload_media(str(path.with_name("cover.jpg")))

    # Create draft
    result = client.create_draft(edition["title"], edition["content"], thumb)
    media_id = result.get("media_id")
    if not media_id:
        raise RuntimeError(
            "The draft submission returned no media ID. Check the WeChat draft box before retrying."
        )

    _save_receipt(path, raw, result, thumb, "direct")
    logger.info("Edition synced to the WeChat draft box.")


def _find_existing_draft(client: WeChatClient, title: str) -> str | None:
    """Check if a draft with the given title already exists."""
    offset = 0
    while True:
        page = client.get_draft_list(offset=offset, count=20, no_content=0)
        drafts = page.get("item") or []
        for draft in drafts:
            if any(article["title"] == title for article in draft["content"]["news_item"]):
                return draft["media_id"]
        offset += len(drafts)
        if not drafts or offset >= page.get("total_count", 0):
            return None


def _save_receipt(
    path: Path,
    raw: bytes,
    result: dict,
    cover_media_id: str,
    mode: str,
) -> None:
    """Save sync receipt."""
    receipt = path.with_name("wechat-draft-receipt.json")
    receipt.write_text(
        json.dumps(
            {
                "app_id": "proxy" if mode == "proxy" else result.get("app_id", "unknown"),
                "fingerprint": hashlib.sha256(raw).hexdigest(),
                "cover_media_id": cover_media_id,
                "media_id": result.get("media_id"),
                "mode": mode,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", type=Path)
    parser.add_argument(
        "--mode",
        choices=["direct", "proxy"],
        default="direct",
        help="Sync mode: direct calls WeChat API from this runner; proxy posts to Render.",
    )
    parser.add_argument(
        "--proxy-url",
        default=None,
        help="Render webhook URL (required when mode=proxy).",
    )
    parser.add_argument(
        "--proxy-token",
        default=None,
        help="Render webhook auth token (required when mode=proxy).",
    )
    options = parser.parse_args()
    try:
        create_draft(options.edition, options.mode, options.proxy_url, options.proxy_token)
    except (OSError, RuntimeError, KeyError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()