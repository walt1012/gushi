"""Rolling archive and repeat detection for selected news stories."""

import json
import os
import subprocess
import tempfile
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any
from zipfile import BadZipFile, ZipFile

from gushi.infra.config import CHINA, HISTORY_WINDOW_DAYS, MIN_PASSAGE_WORDS
from gushi.infra.utils import canonical_url, grams, normalized, title_key
from gushi.infra.utils.exceptions import DigestError

WINDOW = 30
FILENAME = "story-history.json"
MAX_ARTIFACT_BYTES = 50 * 1024 * 1024


class StoryIndex:
    def __init__(self, records: Iterable[dict[str, Any]] = ()) -> None:
        self.urls: dict[tuple[str, bool], str] = {}
        self.titles: dict[tuple[str, bool], str] = {}
        self.passages: list[tuple[set[str], bool, str]] = []
        self.headlines: list[str] = []
        self.excluded: dict[int, str] = {}
        # Inverted index: gram -> list of passage indices for fast matching.
        self._gram_index: dict[str, list[int]] = {}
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
                idx = len(self.passages)
                self.passages.append((words, status, day))
                for gram in words:
                    self._gram_index.setdefault(gram, []).append(idx)

    def match(
        self,
        url: str,
        title: str,
        text: str,
        cancelled: bool = False,
        today: date | None = None,
    ) -> str | None:
        hit = self.urls.get((canonical_url(url), cancelled)) or self.titles.get(
            (title_key(title), cancelled)
        )
        if hit and (today is None or hit != str(today)):
            return hit
        words = grams(normalized(text[:600]), 5)
        if len(words) < MIN_PASSAGE_WORDS:
            return None
        candidate_indices: set[int] = set()
        for gram in words:
            candidate_indices.update(self._gram_index.get(gram, ()))
        for idx in candidate_indices:
            other, status, day = self.passages[idx]
            if today is not None and day == str(today):
                continue
            if status == cancelled and len(words & other) >= 0.55 * min(len(words), len(other)):
                return day
        return None


def previous(records: list[dict[str, Any]], day: Any) -> list[dict[str, Any]]:
    result = []
    for r in records:
        try:
            day_value = date.fromisoformat(r["day"])
        except (ValueError, KeyError, TypeError):
            # 归档数据损坏：跳过该条目，不中断整体重建。
            continue
        if day - timedelta(days=HISTORY_WINDOW_DAYS) <= day_value < day:
            result.append(r)
    return result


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


def legacy_records(edition: dict, candidates: list[dict]) -> list[dict]:
    from bs4 import BeautifulSoup

    selected = {row["url"]: row for row in candidates if row.get("selected")}
    result = []
    soup = BeautifulSoup(edition.get("content", ""), "html.parser")
    for section in soup.select("section.story"):
        anchor = section.select_one("a[href]")
        if anchor is None:
            continue
        url = anchor.get("href", "")
        h2 = section.find("h2")
        title = h2.get_text(strip=True) if h2 else ""
        source = selected.get(url, {})
        result.append(
            {
                "day": edition.get("date", ""),
                "url": url,
                "headline": title,
                "title": source.get("title", title),
                "excerpt": source.get("excerpt", ""),
                "copy": " ".join(p.get_text() for p in section.select("p:not(.source)"))[:350],
            }
        )
    return result


def _read_zip_member(api: str, artifact_id: int, member: str) -> Any:
    """Download a GitHub Actions artifact and read one JSON member from it.

    Raises DigestError if the artifact is missing, too large, or not valid JSON.
    """
    data = subprocess.check_output(["gh", "api", f"{api}/artifacts/{artifact_id}/zip"], timeout=90)
    if len(data) > MAX_ARTIFACT_BYTES:
        raise DigestError(f"Artifact {artifact_id} exceeds {MAX_ARTIFACT_BYTES} bytes")
    try:
        with ZipFile(BytesIO(data)) as archive:
            total = sum(info.file_size for info in archive.infolist())
            if total > MAX_ARTIFACT_BYTES:
                raise DigestError(
                    f"Artifact {artifact_id} uncompressed size exceeds {MAX_ARTIFACT_BYTES} bytes"
                )
            if member not in archive.namelist():
                raise DigestError(f"Artifact {artifact_id} missing member {member!r}")
            return json.loads(archive.read(member))
    except (BadZipFile, json.JSONDecodeError) as error:
        raise DigestError(f"Artifact {artifact_id} is not a valid zip/json: {error}") from error


def restore(day: date, branch: str) -> list[dict]:
    """Read successful default-branch runs only. Stop at the latest rolling archive."""

    def gh(*args):
        return subprocess.check_output(["gh", *args], timeout=90)

    repository = os.environ.get("GITHUB_REPOSITORY", "")
    if not repository:
        raise DigestError("GITHUB_REPOSITORY is not set")
    api = f"repos/{repository}/actions"
    by_date: dict[str, list[dict]] = {}

    runs_raw = gh(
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
    try:
        runs = json.loads(runs_raw)
    except json.JSONDecodeError as error:
        raise DigestError(f"Failed to parse run list: {error}") from error

    for run in sorted(runs, key=lambda r: r.get("createdAt", ""), reverse=True):
        if run.get("event") not in {"schedule", "workflow_dispatch"}:
            continue
        try:
            created = datetime.fromisoformat(run["createdAt"]).astimezone(CHINA)
        except (ValueError, KeyError, TypeError):
            continue
        date_str = str(created.date())
        if date_str in by_date:
            continue
        run_id = run.get("databaseId")
        if run_id is None:
            continue
        try:
            artifacts_raw = gh("api", f"{api}/runs/{run_id}/artifacts?per_page=100")
            artifacts = json.loads(artifacts_raw).get("artifacts", [])
        except (json.JSONDecodeError, KeyError, TypeError):
            continue
        available = [a for a in artifacts if not a.get("expired")]
        for prefix in ("gushi-stories-", "gushi-digest-"):
            matches = [a for a in available if a.get("name", "").startswith(f"{prefix}{run_id}-")]
            if not matches:
                continue
            artifact = max(matches, key=lambda a: a.get("id", 0))
            artifact_id = artifact.get("id")
            if artifact_id is None:
                continue
            try:
                if prefix == "gushi-stories-":
                    by_date[date_str] = _read_zip_member(api, artifact_id, FILENAME)
                    continue
                edition = _read_zip_member(api, artifact_id, "edition.json")
                if (
                    edition.get("demo", True)
                    or not edition.get("entries")
                    or "story_history" in edition
                    or edition.get("date") in by_date
                ):
                    continue
                candidates_name = "candidates.json"
                try:
                    namelist = ZipFile(
                        BytesIO(gh("api", f"{api}/artifacts/{artifact_id}/zip"))
                    ).namelist()
                except BadZipFile:
                    namelist = []
                candidates = (
                    _read_zip_member(api, artifact_id, candidates_name)
                    if candidates_name in namelist
                    else []
                )
                by_date[date_str] = legacy_records(edition, candidates)
            except DigestError:
                continue

    return [row for rows in by_date.values() for row in rows]


def write_history_file(path: Path, rows: list[dict]) -> None:
    """Atomically write story-history JSON to ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".story-history-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp:
            json.dump(rows, tmp, ensure_ascii=False)
            tmp.write("\n")
        Path(tmp_name).replace(path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


if __name__ == "__main__":
    today = datetime.now(CHINA).date()
    default_branch = os.environ.get("DEFAULT_BRANCH", "main")
    rows = restore(today, default_branch)
    write_history_file(Path(FILENAME), rows)
    print(f"Restored {len(rows)} selected stories.")

__all__ = [
    "FILENAME",
    "MIN_PASSAGE_WORDS",
    "StoryIndex",
    "WINDOW",
    "canonical_url",
    "legacy_records",
    "normalized",
    "previous",
    "record",
    "restore",
    "title_key",
    "write_history_file",
]
