#!/usr/bin/env python3
"""Fetch weekly cover photos from Wikimedia Commons for Gushi."""

import json
import os
import random
import urllib.parse
import warnings
from pathlib import Path

import requests

# Suppress SSL warnings for macOS cert issues
warnings.filterwarnings(
    "ignore", category=requests.packages.urllib3.exceptions.InsecureRequestWarning
)

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
COVERS_DIR = ASSETS_DIR / "covers"
COVERS_JSON = ASSETS_DIR / "covers.json"

# Wikimedia Commons API
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
SEARCH_TERMS = [
    "Gushi Henan",
    "固始",
    "Gushi County",
    "Huaihe River Gushi",
    "Shihe River Gushi",
    "Gushi landscape",
    "Gushi architecture",
]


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
    headers = {"User-Agent": "GushiLifeDigest/1.0 (https://github.com/walt1012/gushi)"}
    try:
        resp = requests.get(COMMONS_API, params=params, headers=headers, timeout=30)
        resp.raise_for_status()
        results = resp.json().get("query", {}).get("search", [])
        # Filter out non-images
        filtered = []
        for r in results:
            title = r.get("title", "").replace("File:", "")
            if not any(
                title.lower().endswith(ext)
                for ext in [
                    ".pdf",
                    ".svg",
                    ".webp",
                    ".tiff",
                    ".gif",
                    ".ogg",
                    ".ogv",
                    ".mid",
                    ".djvu",
                ]
            ):
                filtered.append(r)
        return filtered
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
    headers = {"User-Agent": "GushiLifeDigest/1.0 (https://github.com/walt1012/gushi)"}
    try:
        resp = requests.get(COMMONS_API, params=params, headers=headers, timeout=30)
        resp.raise_for_status()
        pages = resp.json().get("query", {}).get("pages", {})
        for page in pages.values():
            if "imageinfo" in page:
                # Only accept image MIME types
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
    """Download image from URL."""
    headers = {
        "User-Agent": "GushiLifeDigest/1.0 (https://github.com/walt1012/gushi)",
        "Referer": "https://commons.wikimedia.org/",
    }
    try:
        resp = requests.get(url, headers=headers, timeout=30, stream=True, verify=False)
        resp.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in resp.iter_content(chunk_size=8192):
                f.write(chunk)
        return True
    except Exception as e:
        print(f"Download failed: {e}")
        return False


def sanitize_filename(title: str) -> str:
    """Create safe filename from title."""
    safe = "".join(c if c.isalnum() or c in " -_" else "_" for c in title)
    safe = "_".join(safe.split())[:100]
    return safe


def main():
    COVERS_DIR.mkdir(parents=True, exist_ok=True)

    # Clear previous weekly covers: remove all image files under covers/
    for existing in COVERS_DIR.iterdir():
        if existing.is_file():
            existing.unlink()

    # Rebuild covers.json: keep rotation, clear weeks and weekly_photos
    with open(COVERS_JSON, encoding="utf-8") as f:
        data = json.load(f)
    data["weeks"] = {}
    data["weekly_photos"] = []

    existing_files = set()
    for section in ["rotation", "weekly_photos"]:
        for item in data.get(section, []):
            existing_files.add(item["file"])

    # Search for new images
    all_results = []
    for term in SEARCH_TERMS:
        results = search_commons(term, limit=15)
        for r in results:
            title = r.get("title", "").replace("File:", "")
            if title not in existing_files and not any(
                ext in title.lower() for ext in [".svg", ".png", ".gif", ".webp", ".tiff"]
            ):
                all_results.append({"title": title, "pageid": r.get("pageid")})

    # Deduplicate
    seen = set()
    unique_results = []
    for r in all_results:
        if r["title"] not in seen:
            seen.add(r["title"])
            unique_results.append(r)

    # Randomly select 10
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

        # Generate filename
        sanitize_filename(result["title"])
        ext = ".jpg"  # default
        if "url" in imageinfo:
            url_ext = os.path.splitext(urllib.parse.urlparse(imageinfo["url"]).path)[1]
            if url_ext:
                ext = url_ext
        filename = f"covers/commons-{info.get('pageid', 'unknown')}{ext}"
        dest = ASSETS_DIR / filename

        if download_image(thumb_url, dest):
            week_files.append(filename)

            # Extract metadata
            def get_meta(key, default="", meta=extmeta):
                return meta.get(key, {}).get("value", default)

            photo = {
                "file": filename,
                "title": get_meta("ImageDescription", result["title"]),
                "artist": get_meta("Artist", "Unknown"),
                "year": get_meta("DateTimeOriginal", "").split("-")[0]
                if get_meta("DateTimeOriginal")
                else None,
                "source_url": get_meta(
                    "LicenseUrl", f"https://commons.wikimedia.org/wiki/File:{result['title']}"
                ),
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

    # Add to weekly rotation
    from datetime import date

    week_key = str(date.today())
    data.setdefault("weeks", {})[week_key] = week_files
    data.setdefault("weekly_photos", []).extend(week_photos)

    # Save
    with open(COVERS_JSON, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print(f"Added {len(week_photos)} new weekly covers for {week_key}")


if __name__ == "__main__":
    main()
