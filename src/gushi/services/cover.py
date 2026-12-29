"""Build a cover image from selected stories' article pages."""

import os
import random
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import requests

from gushi.infra.config import USER_AGENT
from gushi.services.fetch import article_page

ASSETS_DIR = Path(__file__).resolve().parents[3] / "assets"
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MIN_IMAGE_WIDTH = 500
MIN_IMAGE_HEIGHT = 300


def _image_dimensions(data: bytes) -> tuple[int, int] | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data[:6] in (b"GIF87a", b"GIF89a") and len(data) >= 10:
        return int.from_bytes(data[6:8], "little"), int.from_bytes(data[8:10], "little")
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data) >= 30:
        chunk = data[12:16]
        if chunk == b"VP8X":
            return (
                int.from_bytes(data[24:27], "little") + 1,
                int.from_bytes(data[27:30], "little") + 1,
            )
        if chunk == b"VP8 ":
            width = int.from_bytes(data[26:28], "little") & 0x3FFF
            height = int.from_bytes(data[28:30], "little") & 0x3FFF
            return width, height
        if chunk == b"VP8L" and len(data) >= 25:
            bits = int.from_bytes(data[21:25], "little")
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if data[:2] == b"\xff\xd8":
        index = 2
        while index + 9 < len(data):
            if data[index] != 0xFF:
                index += 1
                continue
            while index < len(data) and data[index] == 0xFF:
                index += 1
            if index >= len(data):
                break
            marker = data[index]
            index += 1
            if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                continue
            if index + 2 > len(data):
                break
            length = int.from_bytes(data[index : index + 2], "big")
            if length < 2:
                break
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                if index + 7 > len(data):
                    break
                height = int.from_bytes(data[index + 3 : index + 5], "big")
                width = int.from_bytes(data[index + 5 : index + 7], "big")
                return width, height
            index += length
    return None


def _download_cover(image_url: str, dest: Path) -> bool:
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with requests.get(
            image_url,
            headers={"User-Agent": USER_AGENT},
            timeout=(5, 20),
            stream=True,
        ) as response:
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "")
            if not content_type.lower().startswith("image/"):
                return False
            data = bytearray()
            for chunk in response.iter_content(8192):
                if not chunk:
                    continue
                data.extend(chunk)
                if len(data) > MAX_IMAGE_BYTES:
                    raise ValueError("cover image is too large")
            dimensions = _image_dimensions(bytes(data))
            if (
                dimensions is None
                or dimensions[0] < MIN_IMAGE_WIDTH
                or dimensions[1] < MIN_IMAGE_HEIGHT
            ):
                return False
            fd, tmp_name = tempfile.mkstemp(dir=str(dest.parent), prefix=".cover-", suffix=".part")
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(fd, "wb") as file:
                    file.write(data)
                tmp_path.replace(dest)
            except BaseException:
                tmp_path.unlink(missing_ok=True)
                raise
            return True
    except (requests.RequestException, OSError, ValueError):
        return False


def _story_images(story_url: str) -> tuple[str, list[str]]:
    _, metadata = article_page(story_url)
    return story_url, list(metadata.get("images", []))


def build_cover(story_urls: list[str], day: date, dest_dir: Path) -> dict | None:
    """Fetch candidate images from story URLs and save one directly as cover.jpg."""
    image_sources: dict[str, str] = {}
    image_urls: list[str] = []
    if story_urls:
        with ThreadPoolExecutor(max_workers=min(6, len(story_urls))) as pool:
            story_results = list(pool.map(_story_images, story_urls))
    else:
        story_results = []
    for story_url, images in story_results:
        for image_url in images:
            if image_url not in image_sources:
                image_sources[image_url] = story_url
                image_urls.append(image_url)

    random.shuffle(image_urls)
    dest = dest_dir / "cover.jpg"
    for image_url in image_urls:
        if not _download_cover(image_url, dest):
            continue
        return {
            "file": "cover.jpg",
            "title": "文章配图",
            "artist": "",
            "year": str(day.year),
            "source_url": image_sources[image_url],
            "license": "",
            "license_url": "",
            "focus_y": random.randint(40, 70),
        }
    return None
