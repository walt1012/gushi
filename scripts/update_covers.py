#!/usr/bin/env python3
"""Fetch weekly cover photos from multiple free image sources for Gushi."""

import json
import os
import random
import re
import tempfile
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
COVERS_DIR = ASSETS_DIR / "covers"
COVERS_JSON = ASSETS_DIR / "covers.json"

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
OPENVERSE_API = "https://api.openverse.org/v1/images/"
CHINA = timezone(timedelta(hours=8))
USER_AGENT = "GushiLifeDigest/1.0 (https://github.com/walt1012/gushi)"
PHOTO_LIMIT = 10
EXCLUDED_EXTENSIONS = (
    ".pdf",
    ".svg",
    ".webp",
    ".tiff",
    ".tif",
    ".gif",
    ".ogg",
    ".ogv",
    ".mid",
    ".djvu",
)
SEARCH_TERMS = [
    "Gushi Henan",
    "固始",
    "固始县",
    "Gushi County",
    "Gushi Henan landscape",
    "Gushi Henan street",
    "Gushi Henan architecture",
    "Huaihe River Gushi",
    "Shihe River Gushi",
    "Gushi Henan countryside",
    "Gushi Henan food",
]


def _is_image_title(title: str) -> bool:
    lowered = title.lower()
    return not any(lowered.endswith(ext) for ext in EXCLUDED_EXTENSIONS)


def search_commons(query: str, limit: int = 20) -> list[dict]:
    """Search Wikimedia Commons for images, newest uploads first."""
    params = {
        "action": "query",
        "format": "json",
        "list": "search",
        "srsearch": query,
        "srnamespace": 6,  # File namespace
        "srlimit": limit,
        "srinfo": "totalhits",
    }
    headers = {"User-Agent": USER_AGENT}
    try:
        resp = requests.get(COMMONS_API, params=params, headers=headers, timeout=30)
        resp.raise_for_status()
        results = resp.json().get("query", {}).get("search", [])
        return [r for r in results if _is_image_title(r.get("title", "").replace("File:", ""))]
    except Exception as e:
        print(f"Commons search failed for '{query}': {e}")
        return []


def search_openverse(query: str, limit: int = 12) -> list[dict]:
    """Search Openverse for freely licensed images, newest first."""
    params = {
        "q": query,
        "page_size": limit,
        "license_type": "commercial,modification",
        "ordering": "-created_on",
    }
    headers = {"User-Agent": USER_AGENT}
    try:
        resp = requests.get(OPENVERSE_API, params=params, headers=headers, timeout=30)
        resp.raise_for_status()
        results = resp.json().get("results", [])
        return [item for item in results if isinstance(item, dict)]
    except Exception as e:
        print(f"Openverse search failed for '{query}': {e}")
        return []


def get_image_info(filename: str) -> dict | None:
    """Get detailed info for a Commons file."""
    params = {
        "action": "query",
        "format": "json",
        "titles": f"File:{filename}",
        "prop": "imageinfo|extmetadata",
        "iiprop": "url|size|mime|thumbmime|thumburl|thumbwidth|thumbheight|timestamp",
        "iiurlwidth": 1200,
        "extmetadata": True,
    }
    headers = {"User-Agent": USER_AGENT}
    try:
        resp = requests.get(COMMONS_API, params=params, headers=headers, timeout=30)
        resp.raise_for_status()
        pages = resp.json().get("query", {}).get("pages", {})
        for page in pages.values():
            if "imageinfo" in page:
                ii = page["imageinfo"][0]
                mime = ii.get("mime", "")
                if not mime.startswith("image/"):
                    return None
                return page
        return None
    except Exception as e:
        print(f"Get image info failed for '{filename}': {e}")
        return None


def download_image(url: str, dest: Path) -> bool:
    """Download image to a temporary file, then replace ``dest`` atomically."""
    headers = {
        "User-Agent": USER_AGENT,
        "Referer": "https://commons.wikimedia.org/",
    }
    tmp_path: Path | None = None
    try:
        with requests.get(url, headers=headers, timeout=30, stream=True) as resp:
            resp.raise_for_status()
            content_type = resp.headers.get("Content-Type", "")
            if content_type and not content_type.lower().startswith("image/"):
                print(f"Download skipped (not an image, {content_type}): {url}")
                return False
            fd, tmp_name = tempfile.mkstemp(dir=str(dest.parent), prefix=".cover-", suffix=".part")
            tmp_path = Path(tmp_name)
            with os.fdopen(fd, "wb") as f:
                for chunk in resp.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
        tmp_path.replace(dest)
        return True
    except Exception as e:
        print(f"Download failed: {e}")
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass
        return False


def _commons_file_url(title: str) -> str:
    return "https://commons.wikimedia.org/wiki/File:" + urllib.parse.quote(title.replace(" ", "_"))


def _write_json_atomic(path: Path, data: dict) -> None:
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".covers-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp:
            json.dump(data, tmp, ensure_ascii=False, indent=2)
            tmp.write("\n")
        Path(tmp_name).replace(path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _meta_value(metadata: dict, key: str, default: str = "") -> str:
    return metadata.get(key, {}).get("value", default)


def _extension(url: str) -> str:
    ext = os.path.splitext(urllib.parse.urlparse(url).path)[1]
    return ext if ext else ".jpg"


def _candidate_order(candidates: list[dict]):
    """Yield candidates round-robin across sources and query terms."""
    groups: dict[tuple[str, str], list[dict]] = {}
    seen: set[str] = set()
    for candidate in candidates:
        key = f"{candidate['source']}:{candidate['id']}"
        if key in seen:
            continue
        seen.add(key)
        groups.setdefault((candidate["source"], candidate["query"]), []).append(candidate)

    keys = list(groups)
    random.shuffle(keys)
    while any(groups[key] for key in keys):
        for key in keys:
            if groups[key]:
                yield groups[key].pop(0)


def _collect_candidates() -> list[dict]:
    with ThreadPoolExecutor(max_workers=4) as pool:
        commons_results = list(
            pool.map(lambda term: search_commons(term, limit=15), SEARCH_TERMS)
        )
        openverse_results = list(
            pool.map(lambda term: search_openverse(term, limit=12), SEARCH_TERMS)
        )

    candidates: list[dict] = []
    for term, commons, openverse in zip(SEARCH_TERMS, commons_results, openverse_results):
        for raw in commons:
            title = raw.get("title", "").replace("File:", "")
            if title and _is_image_title(title):
                candidates.append(
                    {
                        "source": "commons",
                        "query": term,
                        "id": raw.get("pageid", title),
                        "pageid": raw.get("pageid"),
                        "title": title,
                    }
                )
        for raw in openverse:
            url = raw.get("url") or raw.get("thumbnail")
            image_id = raw.get("id") or raw.get("title")
            if not url or not image_id:
                continue
            candidates.append(
                {
                    "source": "openverse",
                    "query": term,
                    "id": image_id,
                    "title": raw.get("title") or term,
                    "url": url,
                    "page_url": raw.get("foreign_landing_url")
                    or raw.get("detail_url")
                    or "",
                    "artist": raw.get("creator") or "Unknown",
                    "year": str(raw.get("created_on") or "")[:4] or None,
                    "license": raw.get("license") or "",
                    "license_version": raw.get("license_version") or "",
                    "license_url": raw.get("license_url") or "",
                }
            )
    return candidates


def _fetch_commons_photo(candidate: dict, existing_files: set[str]) -> tuple[dict, str] | None:
    info = get_image_info(candidate["title"])
    if not info:
        return None
    imageinfo = info.get("imageinfo", [{}])[0]
    thumb_url = imageinfo.get("thumburl") or imageinfo.get("url")
    if not thumb_url:
        return None
    ext = _extension(imageinfo.get("url", ""))
    if ext.lower() in EXCLUDED_EXTENSIONS:
        return None
    filename = f"covers/commons-{info.get('pageid', 'unknown')}{ext}"
    if filename in existing_files or not download_image(thumb_url, ASSETS_DIR / filename):
        return None

    extmeta = info.get("extmetadata", {})
    source_title = candidate["title"]
    original_date = _meta_value(extmeta, "DateTimeOriginal")
    return (
        {
            "file": filename,
            "title": _meta_value(extmeta, "ImageDescription", source_title),
            "artist": _meta_value(extmeta, "Artist", "Unknown"),
            "year": original_date.split("-")[0] if original_date else None,
            "source_url": _commons_file_url(source_title),
            "license": _meta_value(extmeta, "LicenseShortName", "CC BY-SA 4.0"),
            "license_url": _meta_value(
                extmeta, "LicenseUrl", "https://creativecommons.org/licenses/by-sa/4.0/"
            ),
            "focus_y": random.randint(40, 70),
        },
        filename,
    )


def _fetch_openverse_photo(candidate: dict, existing_files: set[str]) -> tuple[dict, str] | None:
    ext = _extension(candidate["url"])
    if ext.lower() in EXCLUDED_EXTENSIONS:
        return None
    safe_id = re.sub(r"[^A-Za-z0-9_-]", "-", str(candidate["id"]))[:48]
    filename = f"covers/openverse-{safe_id}{ext}"
    if filename in existing_files or not download_image(candidate["url"], ASSETS_DIR / filename):
        return None

    code = candidate.get("license") or ""
    version = candidate.get("license_version") or ""
    license_label = f"CC {code.upper()} {version}".strip() if code else "Unknown"
    return (
        {
            "file": filename,
            "title": candidate["title"],
            "artist": candidate["artist"],
            "year": candidate["year"],
            "source_url": candidate["page_url"],
            "license": license_label,
            "license_url": candidate["license_url"],
            "focus_y": random.randint(40, 70),
        },
        filename,
    )


def main():
    COVERS_DIR.mkdir(parents=True, exist_ok=True)

    with open(COVERS_JSON, encoding="utf-8") as f:
        data = json.load(f)

    rotation_files = {item["file"] for item in data.get("rotation", [])}
    old_weekly_files = {item["file"] for item in data.get("weekly_photos", [])}
    existing_files = rotation_files | old_weekly_files

    week_photos = []
    week_files = []

    for candidate in _candidate_order(_collect_candidates()):
        if len(week_photos) >= PHOTO_LIMIT:
            break
        if candidate["source"] == "commons":
            result = _fetch_commons_photo(candidate, existing_files)
        else:
            result = _fetch_openverse_photo(candidate, existing_files)
        if not result:
            continue
        photo, filename = result
        week_photos.append(photo)
        week_files.append(filename)
        print(f"Added: {photo['title']} -> {filename}")

    if not week_photos:
        print("No new photos fetched")
        return

    week_key = str(datetime.now(CHINA).date())
    data["weekly_photos"] = week_photos
    _write_json_atomic(COVERS_JSON, data)

    # Remove previous weekly-only files after the catalog has been updated.
    new_files = set(week_files)
    for old_file in old_weekly_files - rotation_files - new_files:
        try:
            (ASSETS_DIR / old_file).unlink()
        except OSError:
            pass

    print(f"Added {len(week_photos)} new weekly covers for {week_key}")


if __name__ == "__main__":
    main()
