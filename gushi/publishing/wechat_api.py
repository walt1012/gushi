"""HTTP client for the WeChat Official Accounts API."""

import functools
import json
import time

import requests

from gushi.common.constants import PUBLIC_IP_ECHO

API = "https://api.weixin.qq.com/cgi-bin"
RETRYABLE_ERRORS = {40164, 40014, 40125, 42001, 42002}


@functools.lru_cache(maxsize=1)
def get_egress_ip() -> str:
    """Return the process's public IPv4 address, or 'unknown' if unavailable."""
    try:
        response = requests.get(PUBLIC_IP_ECHO, timeout=5)
        response.raise_for_status()
        ip = response.text.strip()
        if ip:
            return ip
    except requests.RequestException:
        pass
    return "unknown"


def wechat_request(endpoint, *, max_retries=3, base_delay=5, **options):
    """POST to WeChat with retries for transient errors."""
    egress_ip = get_egress_ip()
    print(f"[wechat] egress IP: {egress_ip} → {endpoint}")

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
        if errcode in RETRYABLE_ERRORS and attempt < max_retries:
            current_ip = get_egress_ip()
            print(
                f"[wechat] WeChat error {errcode} (attempt {attempt}/{max_retries}); egress IP now: {current_ip}"
            )
            print(f"[wechat] Waiting {base_delay}s before retry...")
            time.sleep(base_delay)
            continue
        raise RuntimeError(f"{endpoint} returned WeChat error {errcode}")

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
    print(f"Cover uploaded. Material ID: {media_id}")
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
