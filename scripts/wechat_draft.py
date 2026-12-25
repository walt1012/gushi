#!/usr/bin/env python3
"""Create a WeChat public-account draft from one finished edition via Render proxy.

Posts title/content to a Render webhook, which calls the WeChat API from a
fixed IP that can be whitelisted.
"""

import argparse
import hashlib
import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from gushi.infra.utils.logging import get_logger
from gushi.infra.utils.wechat import WeChatProxyClient

COVERS_DIR = Path(__file__).resolve().parent.parent / "assets" / "covers"
logger = get_logger("wechat_draft")


def _random_cover() -> Path:
    covers = [
        path for path in COVERS_DIR.iterdir() if path.suffix.lower() in {".jpg", ".jpeg", ".png"}
    ]
    if not covers:
        raise RuntimeError(f"No cover images found in {COVERS_DIR}")
    return random.choice(covers)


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

    if not (proxy_url and proxy_token):
        raise ValueError("WECHAT_PROXY_URL and WECHAT_PROXY_TOKEN are required")

    client = WeChatProxyClient(proxy_url, proxy_token)

    # Wake up the proxy service before sending the draft.
    # Render free tier spins down after inactivity; the first request may
    # take 20-30s to cold-start.  Retry health check a few times.
    healthy = False
    for attempt in range(3):
        if client.health_check():
            healthy = True
            break
        wait = 10 * (attempt + 1)
        logger.warning(
            "Proxy health check failed (attempt %d/3), waiting %ds before retry",
            attempt + 1,
            wait,
        )
        time.sleep(wait)
    if not healthy:
        logger.warning("Proxy health check failed after 3 attempts, proceeding anyway")

    cover_media_id = client.upload_media(str(_random_cover()))
    if not cover_media_id:
        raise RuntimeError("Cover upload did not return a media_id")

    # Create draft with retry on transient failure.
    result = None
    last_error = None
    for attempt in range(3):
        try:
            result = client.create_draft(
                edition["title"],
                edition["content"],
                cover_media_id=cover_media_id,
            )
            break
        except Exception as error:
            last_error = error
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
    """Save sync receipt."""
    receipt = path.with_name("wechat-draft-receipt.json")
    receipt.write_text(
        json.dumps(
            {
                "app_id": "proxy",
                "fingerprint": hashlib.sha256(raw).hexdigest(),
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
