"""Prepare next week's covers and refresh the GitHub Actions IPv4 snapshot."""

import ipaddress
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

import requests
from bs4 import BeautifulSoup

from news_layout import ASSETS, cover_for


GITHUB_META = "https://api.github.com/meta"
IP_PROBE = "https://api.ipify.org"
IP_SNAPSHOT = Path(__file__).resolve().with_name("github-actions-ipv4.json")
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
MAX_COVER_BYTES = 2 * 1024 * 1024
LANDSCAPE_SUBJECTS = re.compile(
    r"river|bridge|reservoir|ferry|park|country|street|sunset|view|"
    r"史河|淮河|水库|渡口|公园|日落|油菜花|大桥|广场|街景",
    re.IGNORECASE,
)


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def write_ipv4_allowlist(cidrs):
    lines = [cidr.removesuffix("/32") for cidr in cidrs]
    IP_SNAPSHOT.with_suffix(".txt").write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")


def observed_runner_ipv4(session):
    if os.getenv("RUNNER_ENVIRONMENT") != "github-hosted":
        return None
    try:
        response = session.get(IP_PROBE, timeout=(5, 10))
        response.raise_for_status()
        address = ipaddress.IPv4Address(response.text.strip())
        if address.is_global:
            return str(address)
    except (requests.RequestException, ValueError):
        print("The current runner's public IPv4 probe was unavailable.")
    return None


def update_ipv4_snapshot(session, checked_at):
    response = session.get(
        GITHUB_META,
        headers={"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2026-03-10"},
        timeout=(5, 15),
    )
    response.raise_for_status()
    networks = [ipaddress.ip_network(value) for value in response.json()["actions"]]
    ipv4 = [network for network in networks if network.version == 4]
    if not ipv4:
        raise ValueError("GitHub Meta returned no Actions IPv4 ranges.")
    cidrs = [str(network) for network in ipaddress.collapse_addresses(ipv4)]
    snapshot = {
        "source": GITHUB_META,
        "source_field": "actions",
        "checked_at": checked_at.isoformat(timespec="seconds"),
        "source_ipv4_count": len(ipv4),
        "merged_ipv4_count": len(cidrs),
        "observed_runner_ipv4": observed_runner_ipv4(session),
        "ipv4_cidrs": cidrs,
    }
    write_json(IP_SNAPSHOT, snapshot)
    write_ipv4_allowlist(cidrs)
    print(f"GitHub Actions IPv4 ranges: {len(ipv4)} source ranges, {len(cidrs)} merged.")


def commons_query(session, **params):
    response = session.get(
        COMMONS_API,
        params={"action": "query", "format": "json", "formatversion": 2, **params},
        timeout=(5, 15),
    )
    response.raise_for_status()
    result = response.json()
    if "query" not in result:
        raise ValueError("Wikimedia Commons returned no cover results.")
    return result["query"]


def metadata_text(metadata, key):
    value = metadata.get(key, {}).get("value", "")
    return BeautifulSoup(value, "html.parser").get_text(" ", strip=True).strip("\u200b ")


def cover_details(page, info):
    if info.get("mime") != "image/jpeg" or info["width"] < 1200 or info["width"] * 4 < info["height"] * 5:
        return None
    metadata = info.get("extmetadata", {})
    artist = metadata_text(metadata, "Artist")
    license_name = metadata_text(metadata, "LicenseShortName")
    license_url = metadata.get("LicenseUrl", {}).get("value", "")
    source = info["descriptionurl"]
    if not (
        artist and re.fullmatch(r"CC BY(?:-SA)? \d\.\d", license_name)
        and re.fullmatch(r"https://creativecommons\.org/licenses/by(?:-sa)?/\d\.\d/?", license_url)
        and source.startswith("https://commons.wikimedia.org/wiki/File:")
    ):
        return None
    title = metadata_text(metadata, "ImageDescription")
    if not title or len(title) > 42:
        title = Path(page["title"].removeprefix("File:")).stem.split(" - panoramio")[0]
    year = re.search(r"\b(?:19|20)\d{2}\b", metadata_text(metadata, "DateTimeOriginal"))
    return {
        "file": f"covers/commons-{page['pageid']}.jpg",
        "title": title,
        "artist": artist,
        "year": int(year.group()) if year else None,
        "source_url": source,
        "license": license_name,
        "license_url": license_url,
        "focus_y": 55,
    }


def fetch_cover_image(session, info):
    for url in dict.fromkeys((info.get("thumburl"), info.get("url") if info["size"] <= MAX_COVER_BYTES else None)):
        if not url or not url.startswith(("https://upload.wikimedia.org/", "https://thumb.wikimedia.org/")):
            continue
        try:
            with session.get(url, timeout=(4, 12), stream=True) as response:
                response.raise_for_status()
                image = bytearray()
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    image.extend(chunk)
                    if len(image) > MAX_COVER_BYTES:
                        break
        except requests.RequestException:
            continue
        if len(image) <= MAX_COVER_BYTES and image.startswith(b"\xff\xd8\xff"):
            return image
    return None


def new_cover_photos(session, catalog):
    seen_photos = catalog["rotation"] + catalog.get("weekly_photos", []) + [catalog["demo"]]
    seen_titles = {photo["title"] for photo in seen_photos}
    seen_files = {
        unquote(urlsplit(photo["source_url"]).path.rsplit("/", 1)[-1]).replace("_", " ")
        for photo in seen_photos
    }
    members = commons_query(
        session, list="categorymembers", cmtitle="Category:Gushi County",
        cmtype="file", cmsort="timestamp", cmdir="desc", cmlimit=500,
    )["categorymembers"]
    titles = [
        item["title"] for item in members
        if item["title"] not in seen_files and item["title"].lower().endswith((".jpg", ".jpeg"))
        and LANDSCAPE_SUBJECTS.search(item["title"])
    ][:35]
    if not titles:
        return
    pages = commons_query(
        session, titles="|".join(titles), prop="imageinfo", iiprop="url|size|mime|extmetadata",
        iiurlwidth=1280, iiextmetadatalanguage="zh",
        iiextmetadatafilter="Artist|ImageDescription|DateTimeOriginal|LicenseShortName|LicenseUrl",
    )["pages"]
    by_title = {page["title"]: page for page in pages if page.get("imageinfo")}
    added = 0
    for title in titles:
        if title not in by_title:
            continue
        page = by_title[title]
        info = page["imageinfo"][0]
        cover = cover_details(page, info)
        if not cover or cover["title"] in seen_titles:
            continue
        image = fetch_cover_image(session, info)
        if image:
            seen_titles.add(cover["title"])
            added += 1
            yield cover, image
            if added == 7:
                return


def update_weekly_covers(session, today):
    path = ASSETS / "covers.json"
    catalog = json.loads(path.read_text(encoding="utf-8"))
    monday = today + timedelta(days=7 - today.weekday())
    week = monday.isoformat()
    batches = catalog.setdefault("weeks", {})
    if week in batches:
        print(f"The cover batch for {week} is already set.")
        return
    previous = [cover_for(monday - timedelta(days=i))["file"] for i in range(1, 8)]
    weekly_photos = catalog.setdefault("weekly_photos", [])
    batch = []
    try:
        for cover, image in new_cover_photos(session, catalog):
            (ASSETS / cover["file"]).write_bytes(image)
            weekly_photos.append(cover)
            batch.append(cover["file"])
    except (requests.RequestException, KeyError, ValueError) as error:
        print(f"Wikimedia cover refresh was unavailable ({type(error).__name__}).")
    new_count = len(batch)
    available = [photo["file"] for photo in catalog["rotation"] + weekly_photos if photo["file"] not in batch]
    available.sort(key=lambda filename: (filename == previous[0], filename in previous))
    batch.extend(available[:7 - new_count])
    if len(batch) != 7 or len(set(batch)) != 7:
        raise ValueError("The cover catalog could not supply seven different photos.")
    batches[week] = batch
    write_json(path, catalog)
    print(f"Prepared seven daily covers for the week of {week}, including {new_count} new photos.")


def main():
    now = datetime.now(timezone.utc)
    today = now.astimezone(timezone(timedelta(hours=8))).date()
    with requests.Session() as session:
        session.headers["User-Agent"] = "GushiLifeDigest/1.0 (https://github.com/walt1012/gushi)"
        update_ipv4_snapshot(session, now)
        update_weekly_covers(session, today)


if __name__ == "__main__":
    main()
