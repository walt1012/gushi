"""Create a WeChat public-account draft from one finished edition.

Supports two modes:

* ``direct`` (default) -- call the WeChat API directly from GitHub Actions.
  Works when the runner egress IP is whitelisted by WeChat.
* ``proxy`` -- POST title/content to a Serv00 webhook, which calls the WeChat
  API from a fixed IP that can be whitelisted.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))  # noqa: E402

import argparse
import functools
import hashlib
import json
import time
from urllib.parse import urlsplit

import requests  # noqa: E402

from gushi.utils.env import get_env  # noqa: E402
from gushi.utils.logging import get_logger  # noqa: E402

API = "https://api.weixin.qq.com/cgi-bin"
IP_ECHO = "https://api.ipify.org"
# WeChat error codes that warrant a retry after IP refresh
RETRYABLE_ERRORS = {
    40164,  # invalid ip
    40014,  # invalid token
    40125,  # invalid appsecret
    42001,  # token expired
    42002,  # token expired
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


def wechat_request(
    endpoint,
    *,
    max_retries=6,
    base_delay=10,
    token=None,
    refresh_token=None,
    **options,
):
    """
    POST to WeChat API with retry on transient errors.

    Logs egress IP on first attempt and on each retry for 40164.
    On IP-related errors (40164), attempts to refresh the access token since
    WeChat may bind tokens to egress IP addresses.
    """
    egress_ip = get_egress_ip()
    logger.info("[wechat] egress IP: %s → %s", egress_ip, endpoint)

    for attempt in range(1, max_retries + 1):
        try:
            current_token = refresh_token() if refresh_token else token
            if current_token:
                options["params"] = {"access_token": current_token}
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
            # If it's an IP error, force token refresh on next attempt
            if errcode == 40164 and refresh_token:
                logger.warning(
                    "[wechat] IP-related error %d; will refresh access token on next attempt",
                    errcode,
                )
            logger.warning("[wechat] Waiting %ds before retry...", base_delay)
            time.sleep(base_delay)
            continue

        raise RuntimeError(f"{endpoint} returned WeChat error {errcode}")

    # Should not reach here, but keep for type checkers
    raise RuntimeError(f"{endpoint} failed after {max_retries} attempts")


def wechat_post(endpoint, data, token=None, refresh_token=None):
    return wechat_request(
        endpoint,
        params={"access_token": token} if token else None,
        data=json.dumps(data, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        refresh_token=refresh_token,
    )


def upload_cover(path, token, refresh_token=None):
    image = path.read_bytes()
    if not image.startswith(b"\xff\xd8\xff"):
        raise ValueError(f"{path.name} must be a JPEG image")
    result = wechat_request(
        "material/add_material",
        params={"access_token": token, "type": "image"},
        files={"media": (path.name, image, "image/jpeg")},
        refresh_token=refresh_token,
    )
    media_id = result.get("media_id")
    if not media_id:
        raise RuntimeError(
            "The cover upload returned no media ID. Check the WeChat material library before retrying."
        )
    logger.info("Cover uploaded. Material ID: %s", media_id)
    return media_id


def draft_with_title(title, token, refresh_token=None):
    offset = 0
    while True:
        page = wechat_post(
            "draft/batchget",
            {"offset": offset, "count": 20, "no_content": 0},
            token,
            refresh_token=refresh_token,
        )
        drafts = page.get("item") or []
        for draft in drafts:
            if any(article["title"] == title for article in draft["content"]["news_item"]):
                return draft["media_id"]
        offset += len(drafts)
        if not drafts or offset >= page["total_count"]:
            return None


def proxy_request(
    url,
    token,
    title,
    content,
    cover_media_id="",
    max_retries=3,
    base_delay=30,
):
    """POST to the proxy webhook with retry on transient errors.

    The proxy owns the WeChat app credentials and calls the WeChat API from a
    fixed egress IP that can be whitelisted.

    Caller is responsible for waking up the proxy service before calling this
    function (see _wake_up_proxy).
    """
    payload = {
        "title": title,
        "content": content,
        "cover_media_id": cover_media_id or "",
    }
    headers = {"Content-Type": "application/json; charset=utf-8"}
    full_url = f"{url.rstrip('/')}/draft?token={token}"

    for attempt in range(1, max_retries + 1):
        try:
            response = requests.post(
                full_url,
                json=payload,
                headers=headers,
                timeout=(5, 120),
            )
            response.raise_for_status()
            result = response.json()
            if not isinstance(result, dict):
                raise ValueError("Unexpected response format")
        except (requests.RequestException, ValueError) as exc:
            if attempt == max_retries:
                raise RuntimeError(
                    f"proxy {url} returned an invalid response after {max_retries} attempts. "
                    "Check the proxy dashboard before retrying."
                ) from None
            print(
                f"[proxy] attempt {attempt}/{max_retries} failed: {exc}; retrying in {base_delay}s..."
            )
            time.sleep(base_delay)
            continue

        errcode = result.get("errcode", 0)
        if errcode == 0:
            return result

        if attempt < max_retries:
            logger.warning("[proxy] error %d (attempt %d/%d)", errcode, attempt, max_retries)
            time.sleep(base_delay)
            continue

        raise RuntimeError(f"proxy returned error {errcode}")

    raise RuntimeError(f"proxy {url} failed after {max_retries} attempts")


def _wake_up_proxy(health_url, timeout=120):
    """Send GET /health to wake up a Render free-tier service.

    Render spins down idle web services; a light GET request brings them back
    up. Errors here are non-fatal -- the subsequent POST will also wake it.
    """
    try:
        resp = requests.get(health_url, timeout=timeout)
        logger.info("[proxy] wake-up GET /health -> %s", resp.status_code)
    except requests.RequestException as exc:
        logger.warning("[proxy] wake-up GET /health failed: %s", exc)


def create_draft(path, mode="direct", proxy_url=None, proxy_token=None):
    raw = path.read_bytes()
    edition = json.loads(raw)
    if edition["demo"]:
        raise ValueError("Use a live edition for WeChat sync")
    if edition["entries"] == 0:
        print("This edition has no stories to sync.")
        return
    if edition.get("history") is False:
        raise ValueError("Add the On This Day item before syncing this edition")

    if mode == "proxy":
        if not (proxy_url and proxy_token):
            raise ValueError("WECHAT_PROXY_URL and WECHAT_PROXY_TOKEN are required for proxy mode")
        cover_media_id = edition.get("cover_media_id", "") or ""

        # Wake up the proxy service before sending the draft
        parsed = urlsplit(proxy_url)
        health_url = f"{parsed.scheme}://{parsed.netloc}/health"
        _wake_up_proxy(health_url)

        # Upload cover image first if available
        cover_path = path.with_name("cover.jpg")
        if cover_media_id and cover_path.exists():
            cover_media_id = (
                upload_cover_to_proxy(proxy_url, proxy_token, cover_path) or cover_media_id
            )

        result = proxy_request(
            proxy_url,
            proxy_token,
            edition["title"],
            edition["content"],
            cover_media_id=cover_media_id or None,
        )
        media_id = result.get("media_id")
        if not media_id:
            raise RuntimeError(
                "The draft submission returned no media ID. Check the WeChat draft box before retrying."
            )
        receipt = path.with_name("wechat-draft-receipt.json")
        receipt.write_text(
            json.dumps(
                {
                    "app_id": "proxy",
                    "fingerprint": hashlib.sha256(raw).hexdigest(),
                    "cover_media_id": cover_media_id,
                    "media_id": media_id,
                    "mode": "proxy",
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        logger.info("Edition synced to the WeChat draft box via proxy.")
        return

    # Direct mode: call WeChat API from this runner.
    app_id = get_env("WECHAT_APP_ID")
    app_secret = get_env("WECHAT_APP_SECRET")
    if not (app_id and app_secret):
        raise ValueError("Set WECHAT_APP_ID and WECHAT_APP_SECRET for direct mode")
    credentials = {
        "grant_type": "client_credential",
        "appid": app_id,
        "secret": app_secret,
        "force_refresh": False,
    }

    def refresh_token():
        return wechat_post("stable_token", credentials)["access_token"]

    token = refresh_token()
    media_id = draft_with_title(edition["title"], token, refresh_token=refresh_token)
    if media_id:
        logger.info("This edition is already in the WeChat draft box.")
        return
    thumb = upload_cover(path.with_name("cover.jpg"), token, refresh_token=refresh_token)
    article = {
        "article_type": "news",
        "title": edition["title"],
        "content": edition["content"],
        "thumb_media_id": thumb,
    }
    media_id = wechat_post(
        "draft/add", {"articles": [article]}, token, refresh_token=refresh_token
    ).get("media_id")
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
                "mode": "direct",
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
    parser.add_argument(
        "--mode",
        choices=["direct", "proxy"],
        default="direct",
        help="Sync mode: direct calls WeChat API from this runner; proxy posts to Serv00.",
    )
    parser.add_argument(
        "--proxy-url",
        default=None,
        help="Serv00 webhook URL (required when mode=proxy).",
    )
    parser.add_argument(
        "--proxy-token",
        default=None,
        help="Serv00 webhook auth token (required when mode=proxy).",
    )
    options = parser.parse_args()
    try:
        create_draft(options.edition, options.mode, options.proxy_url, options.proxy_token)
    except (OSError, RuntimeError, KeyError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()


def upload_cover_to_proxy(proxy_url, proxy_token, cover_path):
    """Upload cover image to proxy service and return media_id."""
    parsed = urlsplit(proxy_url)
    upload_url = f"{parsed.scheme}://{parsed.netloc}/media/upload?token={proxy_token}"

    with open(cover_path, "rb") as f:
        files = {"media": (cover_path.name, f, "image/jpeg")}
        response = requests.post(upload_url, files=files, timeout=60)

    response.raise_for_status()
    result = response.json()
    media_id = result.get("media_id")
    if not media_id:
        logger.warning("Cover upload returned no media_id: %s", result)
        return None
    logger.info("Cover uploaded: media_id=%s", media_id)
    return media_id
