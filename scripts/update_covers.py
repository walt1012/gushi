#!/usr/bin/env python3
"""Fetch weekly cover photos from Wikimedia Commons for Gushi."""

import json
import os
import random
import tempfile
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
COVERS_DIR = ASSETS_DIR / "covers"
COVERS_JSON = ASSETS_DIR / "covers.json"

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
CHINA = timezone(timedelta(hours=8))
USER_AGENT = "GushiLifeDigest/1.0 (https://github.com/walt1012/gushi)"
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
    "Gushi County",
    "Huaihe River Gushi",
    "Shihe River Gushi",
    "Gushi landscape",
    "Gushi architecture",
]


def _is_image_title(title: str) -> bool:
    lowered = title.lower()
    return not any(lowered.endswith(ext) for ext in EXCLUDED_EXTENSIONS)


def search_commons(query: str, limit: int = 20) -> list[dict]:
    """Search Wikimedia Commons for images."""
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
        print(f"Search failed for '{query}': {e}")
        return []


def get_image_info(filename: str) -> dict | None:
    """Get detailed info for a file."""
    params = {
        "action": "query",
        "format": "json",
        "titles": f"File:{filename}",
        "prop": "imageinfo|extmetadata",
        "iiprop": "url|size|mime|thumbmime|thumburl|thumbwidth|thumbheight",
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


def main():
    COVERS_DIR.mkdir(parents=True, exist_ok=True)

    with open(COVERS_JSON, encoding="utf-8") as f:
        data = json.load(f)

    rotation_files = {item["file"] for item in data.get("rotation", [])}
    old_weekly_files = {item["file"] for item in data.get("weekly_photos", [])}
    existing_files = rotation_files | old_weekly_files

    # Search for new images
    all_results = []
    for term in SEARCH_TERMS:
        results = search_commons(term, limit=15)
        for r in results:
            title = r.get("title", "").replace("File:", "")
            if _is_image_title(title):
                all_results.append({"title": title, "pageid": r.get("pageid")})

    seen = set()
    unique_results = []
    for r in all_results:
        if r["title"] not in seen:
            seen.add(r["title"])
            unique_results.append(r)

    random.shuffle(unique_results)
    selected = unique_results[:10]

    week_photos = []
    week_files = []

    for result in selected:
        info = get_image_info(result["title"])
        if not info:
            continue

        imageinfo = info.get("imageinfo", [{}])[0]
        thumb_url = imageinfo.get("thumburl") or imageinfo.get("url")
        extmeta = info.get("extmetadata", {})
        if not thumb_url:
            continue

        ext = ".jpg"
        if "url" in imageinfo:
            url_ext = os.path.splitext(urllib.parse.urlparse(imageinfo["url"]).path)[1]
            if url_ext:
                ext = url_ext
        if ext.lower() in EXCLUDED_EXTENSIONS:
            continue

        filename = f"covers/commons-{info.get('pageid', 'unknown')}{ext}"
        if filename in existing_files:
            continue
        dest = ASSETS_DIR / filename
        if not download_image(thumb_url, dest):
            continue

        week_files.append(filename)

        def get_meta(key, default="", meta=extmeta):
            return meta.get(key, {}).get("value", default)

        source_title = result["title"]
        photo = {
            "file": filename,
            "title": get_meta("ImageDescription", source_title),
            "artist": get_meta("Artist", "Unknown"),
            "year": get_meta("DateTimeOriginal", "").split("-")[0]
            if get_meta("DateTimeOriginal")
            else None,
            "source_url": _commons_file_url(source_title),
            "license": get_meta("LicenseShortName", "CC BY-SA 4.0"),
            "license_url": get_meta(
                "LicenseUrl", "https://creativecommons.org/licenses/by-sa/4.0/"
            ),
            "focus_y": random.randint(40, 70),
        }
        week_photos.append(photo)
        print(f"Added: {photo['title']} -> {filename}")

    if not week_photos:
        print("No new photos fetched")
        return

    week_key = str(datetime.now(CHINA).date())
    data["weeks"] = {week_key: week_files}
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
