#!/usr/bin/env python3
"""Create a WeChat public-account draft from one finished edition via Render proxy.

Posts title/content to a Render webhook, which calls the WeChat API from a
fixed IP that can be whitelisted.
"""

import argparse
import hashlib
import json
import os
import random
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from gushi.infra.utils import atomic_write
from gushi.infra.utils.logging import get_logger
from gushi.infra.utils.wechat_client import WeChatProxyClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = PROJECT_ROOT / "assets"
COVERS_DIR = ASSETS_DIR / "covers"
logger = get_logger("wechat_draft")


def _random_cover() -> Path:
    covers = [
        path for path in COVERS_DIR.iterdir() if path.suffix.lower() in {".jpg", ".jpeg", ".png"}
    ]
    if not covers:
        raise RuntimeError(f"No cover images found in {COVERS_DIR}")
    return random.choice(covers)


def _cover_for(edition: dict, edition_path: Path) -> Path:
    local_cover = edition_path.parent / "cover.jpg"
    if local_cover.is_file():
        return local_cover
    cover = edition.get("cover")
    if isinstance(cover, str) and cover:
        path = ASSETS_DIR / cover
        if path.is_file() and path.suffix.lower() in {".jpg", ".jpeg", ".png"}:
            return path
    return _random_cover()


def create_draft(
    path: Path,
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

    proxy_url = proxy_url or os.environ.get("WECHAT_PROXY_URL", "")
    proxy_token = proxy_token or os.environ.get("WECHAT_PROXY_TOKEN", "")
    if not (proxy_url and proxy_token):
        raise ValueError("WECHAT_PROXY_URL and WECHAT_PROXY_TOKEN are required")

    client = WeChatProxyClient(proxy_url, proxy_token)

    # Wake up the proxy service before sending the draft.
    # Render free tier spins down after inactivity; the first request may
    # take 20-30s to cold-start.  Retry health check a few times.
    healthy = False
    for attempt in range(4):
        if client.health_check():
            healthy = True
            break
        if attempt < 3:
            wait = 30 * (attempt + 1)
            logger.warning(
                "Proxy health check failed (attempt %d/4), waiting %ds before retry",
                attempt + 1,
                wait,
            )
            time.sleep(wait)
    if not healthy:
        raise RuntimeError("Proxy health check failed after 4 attempts")

    cover_media_id = client.upload_media(str(_cover_for(edition, path)))
    if not cover_media_id:
        raise RuntimeError("Cover upload did not return a media_id")

    # Create draft with retry on transient failure. A server response means
    # WeChat may already have created the draft, so retrying could duplicate it.
    result = None
    last_error = None
    for attempt in range(3):
        try:
            result = client.create_draft(
                edition["title"],
                edition["content"],
                cover_media_id=cover_media_id,
                author="walt1012",
                need_open_comment=True,
                only_fans_can_comment=False,
            )
            break
        except Exception as error:
            last_error = error
            if getattr(error, "response", None) is not None:
                raise RuntimeError(f"Create draft rejected by proxy: {error}") from error
            if not isinstance(error, requests.ConnectTimeout):
                # Timeouts and dropped connections are ambiguous: the server may
                # already have created the draft, so never retry them.
                raise RuntimeError(f"Create draft failed: {error}") from error
            wait = 10 * (attempt + 1)
            logger.warning(
                "Create draft failed (attempt %d/3): %s, waiting %ds before retry",
                attempt + 1,
                error,
                wait,
            )
            time.sleep(wait)
    if result is None:
        raise RuntimeError(f"Failed to create WeChat draft after 3 attempts: {last_error}")
    _save_receipt(path, raw, result, "proxy")
    logger.info("Edition synced to the WeChat draft box via proxy.")


def _save_receipt(path: Path, raw: bytes, result: dict, mode: str) -> None:
    """Save sync receipt atomically."""
    receipt = path.with_name("wechat-draft-receipt.json")
    payload = (
        json.dumps(
            {
                "app_id": "proxy",
                "fingerprint": hashlib.sha256(raw).hexdigest(),
                "media_id": result.get("media_id"),
                "mode": mode,
            },
            indent=2,
        )
        + "\n"
    )
    atomic_write(receipt, payload, prefix=".wechat-receipt-")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", type=Path)
    parser.add_argument(
        "--proxy-url",
        default=None,
        help="Render webhook URL.",
    )
    parser.add_argument(
        "--proxy-token",
        default=None,
        help="Render webhook auth token.",
    )
    options = parser.parse_args()
    try:
        create_draft(options.edition, options.proxy_url, options.proxy_token)
    except (OSError, RuntimeError, KeyError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
