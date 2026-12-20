import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

"""Create a WeChat public-account draft from one finished edition."""

import argparse
import functools
import hashlib
import json
import time
from pathlib import Path

import requests

from gushi.utils.env import get_env
from gushi.utils.logging import get_logger

API = "https://api.weixin.qq.com/cgi-bin"
IP_ECHO = "https://api.ipify.org"
# WeChat error codes that warrant a retry after IP refresh
RETRYABLE_ERRORS = {
    40164,
    40014,
    40125,
    42001,
    42002,
}  # 40164=invalid ip, 40014=invalid token, 40125=invalid appsecret, 42001/42002=token expired

logger = get_logger("wechat_draft")


@functools.lru_cache(maxsize=1)
def get_egress_ip():
    """Return current public IPv4 address, or 'unknown' on failure.

    Result is cached for the lifetime of the process; runner egress IP does not
    change mid-run.
    """
    try:
        resp = requests.get(IP_ECHO, timeout=5)
        resp.raise_for_status()
        ip = resp.text.strip()
        if ip:
            return ip
    except requests.RequestException:
        pass
    return "unknown"


def wechat_request(endpoint, *, max_retries=3, base_delay=5, **options):
    """
    POST to WeChat API with retry on transient errors.
    Logs egress IP on first attempt and on each retry for 40164.
    """
    egress_ip = get_egress_ip()
    logger.info("[wechat] egress IP: %s → %s", egress_ip, endpoint)

    for attempt in range(1, max_retries + 1):
        try:
            response = requests.post(
                f"{API}/{endpoint}",
                timeout=(5, 30),
                **options,
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("Unexpected response format")
        except (requests.RequestException, ValueError) as exc:
            if attempt == max_retries:
                raise RuntimeError(
                    f"{endpoint} returned an invalid response after {max_retries} attempts. "
                    "Check the WeChat dashboard before retrying."
                ) from None
            print(
                f"[wechat] attempt {attempt}/{max_retries} failed: {exc}; retrying in {base_delay}s..."
            )
            time.sleep(base_delay)
            continue

        errcode = payload.get("errcode", 0)
        if errcode == 0:
            return payload

        # Log IP on every retryable error for diagnostics
        if errcode in RETRYABLE_ERRORS and attempt < max_retries:
            current_ip = get_egress_ip()
            logger.warning(
                "[wechat] WeChat error %d (attempt %d/%d); egress IP now: %s",
                errcode,
                attempt,
                max_retries,
                current_ip,
            )
            logger.warning("[wechat] Waiting %ds before retry...", base_delay)
            time.sleep(base_delay)
            continue

        raise RuntimeError(f"{endpoint} returned WeChat error {errcode}")

    # Should not reach here, but keep for type checkers
    raise RuntimeError(f"{endpoint} failed after {max_retries} attempts")


def wechat_post(endpoint, data, token=None):
    return wechat_request(
        endpoint,
        params={"access_token": token} if token else None,
        data=json.dumps(data, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
    )


def upload_cover(path, token):
    image = path.read_bytes()
    if not image.startswith(b"\xff\xd8\xff"):
        raise ValueError(f"{path.name} must be a JPEG image")
    result = wechat_request(
        "material/add_material",
        params={"access_token": token, "type": "image"},
        files={"media": (path.name, image, "image/jpeg")},
    )
    media_id = result.get("media_id")
    if not media_id:
        raise RuntimeError(
            "The cover upload returned no media ID. Check the WeChat material library before retrying."
        )
    logger.info("Cover uploaded. Material ID: %s", media_id)
    return media_id


def draft_with_title(title, token):
    offset = 0
    while True:
        page = wechat_post(
            "draft/batchget", {"offset": offset, "count": 20, "no_content": 0}, token
        )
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
        logger.info("This edition is already in the WeChat draft box.")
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
    logger.info("Edition synced to the WeChat draft box.")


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
