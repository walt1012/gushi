"""History event model and story history index."""

from dataclasses import dataclass
from typing import Any, Iterable

from gushi.config import HISTORY_WINDOW_DAYS, MIN_PASSAGE_WORDS
from gushi.utils import canonical_url, grams, normalized, title_key


@dataclass(frozen=True)
class HistoryEvent:
    year: int
    description: str
    source: str
    url: str
    license_url: str = ""


DEMO_HISTORY = HistoryEvent(
    1906,
    "伦敦地铁皮卡迪利线首段开通，连接哈默史密斯和芬斯伯里公园。",
    "伦敦交通局",
    "https://content.tfl.gov.uk/research-guide-41-a-brief-history-of-the-piccadilly-line.pdf#page=2",
)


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
        self.urls[(canonical_url(row["url"]), status)] = day
        self.headlines.append(row["headline"])
        for title in (row["title"], row["headline"]):
            key = title_key(title)
            if key and "政府采购意向" not in key:
                self.titles[(key, status)] = day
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


def previous(records: list[dict[str, Any]], day: Any) -> list[dict[str, Any]]:
    from datetime import date, timedelta
    return [
        r for r in records if day - timedelta(days=HISTORY_WINDOW_DAYS) <= date.fromisoformat(r["day"]) < day
    ]


def record(day: Any, item: Any, source: dict[str, Any] | None = None) -> dict[str, Any]:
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


def legacy_records(edition: dict[str, Any], candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from bs4 import BeautifulSoup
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


def restore(day: Any, branch: str) -> list[dict[str, Any]]:
    import json
    import os
    import subprocess
    from datetime import datetime, timedelta, timezone
    from io import BytesIO
    from zipfile import ZipFile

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
            f">={day - timedelta(days=HISTORY_WINDOW_DAYS + 1)}",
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
        artifacts = json.loads(gh("api", f"{api}/runs/{run_id}/artifacts?per_page=100"))["artifacts"]
        available = [a for a in artifacts if not a["expired"]]
        for prefix in ("gushi-stories-", "gushi-digest-"):
            matches = [a for a in available if a["name"].startswith(f"{prefix}{run_id}-")]
            if not matches:
                continue
            artifact = max(matches, key=lambda a: a["id"])
            with ZipFile(BytesIO(gh("api", f"{api}/artifacts/{artifact['id']}/zip"))) as archive:
                if prefix == "gushi-stories-":
                    return json.loads(archive.read("story-history.json"))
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


FILENAME = "story-history.json"