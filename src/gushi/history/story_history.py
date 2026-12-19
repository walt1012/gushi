"""Compare selected public stories and restore earlier editions from Actions."""

import json
import os
import re
import subprocess
import unicodedata
from collections.abc import Iterable
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit
from zipfile import ZipFile

from bs4 import BeautifulSoup

from gushi.search import grams

WINDOW = 30
FILENAME = "story-history.json"
MIN_PASSAGE_WORDS = 20


def canonical_url(url: str) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").removeprefix("www.")
    params = []
    for key, value in parse_qsl(parts.query):
        if key.lower().startswith("utm_") or key.lower() in {"fbclid", "gclid", "spm"}:
            continue
        if host == "mp.weixin.qq.com" and key in {
            "scene",
            "from",
            "isappinstalled",
            "clicktime",
            "subscene",
        }:
            continue
        params.append((key, value))
    return host + parts.path.rstrip("/") + "?" + urlencode(sorted(params))


def normalized(text: str) -> str:
    return re.sub(r"\W+", "", unicodedata.normalize("NFKC", text)).casefold()


def title_key(title: str) -> str:
    return re.sub(r"^(?:固始县?|县)", "", normalized(title))


def record(day: date, item: Any, source: dict[str, Any] | None = None) -> dict[str, Any]:
    source = source or {}
    return {
        "day": str(day),
        "url": item.url,
        "headline": item.title,
        "title": source.get("title", item.title),
        "excerpt": source.get("excerpt", "")[:350],
        "copy": " ".join(item.public_paragraphs())[:350],
        "cancelled": item.cancelled,
    }


class StoryIndex:
    def __init__(self, records: Iterable[dict[str, Any]] = ()) -> None:
        self.urls: dict[tuple[str, bool], str] = {}
        self.titles: dict[tuple[str, bool], str] = {}
        self.passages: list[tuple[set[str], bool, str]] = []
        self.headlines: list[str] = []
        self.excluded: dict[int, str] = {}
        for row in records:
            self.add(row)

    def add(self, row: dict[str, Any]) -> None:
        day = row["day"]
        status = row.get("cancelled", False)
        self.urls[canonical_url(row["url"]), status] = day
        self.headlines.append(row["headline"])
        for title in (row["title"], row["headline"]):
            key = title_key(title)
            if key and "政府采购意向" not in key:
                self.titles[key, status] = day
        for passage in (row["excerpt"], row["copy"]):
            words = grams(normalized(passage), 5)
            if len(words) >= MIN_PASSAGE_WORDS:
                self.passages.append((words, status, day))

    def match(self, url: str, title: str, text: str, cancelled: bool = False) -> str | None:
        hit = self.urls.get((canonical_url(url), cancelled)) or self.titles.get(
            (title_key(title), cancelled)
        )
        if hit:
            return hit
        words = grams(normalized(text[:600]), 5)
        if len(words) >= MIN_PASSAGE_WORDS:
            for other, status, day in self.passages:
                if status == cancelled and len(words & other) >= 0.55 * min(len(words), len(other)):
                    return day
        return None


def previous(records: list[dict[str, Any]], day: date) -> list[dict[str, Any]]:
    # A rerun edits the same issue. Do not suppress its own stories.
    return [
        r for r in records if day - timedelta(days=WINDOW) <= date.fromisoformat(r["day"]) < day
    ]


def legacy_records(
    edition: dict[str, Any], candidates: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    selected = {row["url"]: row for row in candidates if row["selected"]}
    result = []
    for section in BeautifulSoup(edition["content"], "html.parser").select("section.story"):
        url = section.select_one("a[href]")["href"]
        title = section.h2.get_text(strip=True)
        source = selected.get(url, {})
        result.append(
            {
                "day": edition["date"],
                "url": url,
                "headline": title,
                "title": source.get("title", title),
                "excerpt": source.get("excerpt", ""),
                "copy": " ".join(p.get_text() for p in section.select("p:not(.source)"))[:350],
            }
        )
    return result


def restore(day: date, branch: str) -> list[dict[str, Any]]:
    """Read successful default-branch runs only. Stop at the latest rolling archive."""

    def gh(*args):
        return subprocess.check_output(["gh", *args], timeout=90)

    runs = json.loads(
        gh(
            "run",
            "list",
            "--workflow",
            "digest.yml",
            "--branch",
            branch,
            "--status",
            "success",
            "--created",
            f">={day - timedelta(days=WINDOW + 1)}",
            "--limit",
            "100",
            "--json",
            "databaseId,event,createdAt",
        )
    )
    api = f"repos/{os.environ['GITHUB_REPOSITORY']}/actions"
    by_date = {}
    for run in sorted(runs, key=lambda r: r["createdAt"], reverse=True):
        if run["event"] not in {"schedule", "workflow_dispatch"}:
            continue
        created = datetime.fromisoformat(run["createdAt"]).astimezone(timezone(timedelta(hours=8)))
        if str(created.date()) in by_date:
            continue
        run_id = run["databaseId"]
        artifacts = json.loads(gh("api", f"{api}/runs/{run_id}/artifacts?per_page=100"))[
            "artifacts"
        ]
        available = [a for a in artifacts if not a["expired"]]
        for prefix in ("gushi-stories-", "gushi-digest-"):
            matches = [a for a in available if a["name"].startswith(f"{prefix}{run_id}-")]
            if not matches:
                continue
            artifact = max(matches, key=lambda a: a["id"])
            with ZipFile(BytesIO(gh("api", f"{api}/artifacts/{artifact['id']}/zip"))) as archive:
                if prefix == "gushi-stories-":
                    return json.loads(archive.read(FILENAME))
                # Older runs did not have a separate history artifact.
                if "edition.json" not in archive.namelist():
                    continue
                edition = json.loads(archive.read("edition.json"))
                if (
                    edition.get("demo", True)
                    or not edition.get("entries")
                    or "story_history" in edition
                    or edition["date"] in by_date
                ):
                    continue
                candidates = (
                    json.loads(archive.read("candidates.json"))
                    if "candidates.json" in archive.namelist()
                    else []
                )
                by_date[edition["date"]] = legacy_records(edition, candidates)
    return [row for rows in by_date.values() for row in rows]


if __name__ == "__main__":
    today = datetime.now(timezone(timedelta(hours=8))).date()
    rows = restore(today, os.environ["DEFAULT_BRANCH"])
    # Atomic write to avoid race conditions in concurrent workflow runs
    import tempfile
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=".", delete=False, suffix=".tmp"
    ) as tmp:
        json.dump(rows, tmp, ensure_ascii=False)
        tmp_path = tmp.name
    Path(tmp_path).rename(FILENAME)
    print(f"Restored {len(rows)} selected stories.")
