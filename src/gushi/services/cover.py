"""Build a cover image from selected stories' article pages."""

import os
import random
import tempfile
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import requests

from gushi.infra.config import USER_AGENT
from gushi.services.fetch import article_page

ASSETS_DIR = Path(__file__).resolve().parents[3] / "assets"
COVERS_DIR = ASSETS_DIR / "covers"
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
CONTENT_TYPE_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}
MAX_IMAGE_BYTES = 8 * 1024 * 1024


def _image_extension(url: str, content_type: str) -> str:
    content_type = content_type.split(";", 1)[0].strip().lower()
    if content_type in CONTENT_TYPE_EXTENSIONS:
        return CONTENT_TYPE_EXTENSIONS[content_type]
    extension = Path(urlsplit(url).path).suffix.lower()
    return extension if extension in IMAGE_EXTENSIONS else ".jpg"


def _download_cover(image_url: str, day: date) -> Path | None:
    COVERS_DIR.mkdir(parents=True, exist_ok=True)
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
                return None
            extension = _image_extension(image_url, content_type)
            dest = COVERS_DIR / f"editorial-{day.isoformat()}{extension}"
            fd, tmp_name = tempfile.mkstemp(dir=str(COVERS_DIR), prefix=".cover-", suffix=".part")
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(fd, "wb") as file:
                    total = 0
                    for chunk in response.iter_content(8192):
                        if not chunk:
                            continue
                        total += len(chunk)
                        if total > MAX_IMAGE_BYTES:
                            raise ValueError("cover image is too large")
                        file.write(chunk)
                tmp_path.replace(dest)
            except BaseException:
                tmp_path.unlink(missing_ok=True)
                raise
            return dest
    except (requests.RequestException, OSError, ValueError):
        return None


def build_cover(story_urls: list[str], day: date) -> dict | None:
    """Fetch candidate images from story URLs and return one as the cover."""
    image_sources: dict[str, str] = {}
    image_urls: list[str] = []
    for story_url in story_urls:
        _, metadata = article_page(story_url)
        for image_url in metadata.get("images", []):
            if image_url not in image_sources:
                image_sources[image_url] = story_url
                image_urls.append(image_url)

    random.shuffle(image_urls)
    for image_url in image_urls:
        dest = _download_cover(image_url, day)
        if dest is None:
            continue
        return {
            "file": dest.relative_to(ASSETS_DIR).as_posix(),
            "title": "文章配图",
            "artist": "",
            "year": str(day.year),
            "source_url": image_sources[image_url],
            "license": "",
            "license_url": "",
            "focus_y": random.randint(40, 70),
        }
    return None
