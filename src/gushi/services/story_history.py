"""Rolling archive and repeat detection for selected news stories."""

import json
import os
import subprocess
import tempfile
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any
from zipfile import BadZipFile, ZipFile

from gushi.infra.config import CHINA, STORY_HISTORY_WINDOW_DAYS
from gushi.infra.utils.exceptions import DigestError
from gushi.models.story_index import StoryIndex

FILENAME = "story-history.json"
MAX_ARTIFACT_BYTES = 50 * 1024 * 1024


def _dedupe_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[Any, Any]] = set()
    result = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = (row.get("day"), row.get("url"))
        if key in seen:
            continue
        seen.add(key)
        result.append(row)
    return result


def previous(records: list[dict[str, Any]], day: Any) -> list[dict[str, Any]]:
    result = []
    for r in records:
        try:
            day_value = date.fromisoformat(r["day"])
        except (ValueError, KeyError, TypeError):
            # 归档数据损坏：跳过该条目，不中断整体重建。
            continue
        if day - timedelta(days=STORY_HISTORY_WINDOW_DAYS) <= day_value < day:
            result.append(r)
    return _dedupe_rows(result)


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
                "cancelled": False,
            }
        )
    return result


def _read_artifact_members(api: str, artifact_id: int, members: tuple[str, ...]) -> dict[str, Any]:
    """Download a GitHub Actions artifact once and parse the requested JSON members.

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
            names = set(archive.namelist())
            return {
                member: json.loads(archive.read(member)) for member in members if member in names
            }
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

    try:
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
            f">={day - timedelta(days=STORY_HISTORY_WINDOW_DAYS + 1)}",
            "--limit",
            "100",
            "--json",
            "databaseId,event,createdAt",
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        raise DigestError(f"Failed to list workflow runs: {error}") from error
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
        if created.date() >= day:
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
        except (
            json.JSONDecodeError,
            KeyError,
            TypeError,
            subprocess.CalledProcessError,
            subprocess.TimeoutExpired,
        ):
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
                    members = _read_artifact_members(api, artifact_id, (FILENAME,))
                    if FILENAME not in members:
                        raise DigestError(f"Artifact {artifact_id} missing member {FILENAME!r}")
                    by_date[date_str] = members[FILENAME]
                    continue
                members = _read_artifact_members(
                    api, artifact_id, ("edition.json", "candidates.json")
                )
                edition = members.get("edition.json")
                if not isinstance(edition, dict):
                    raise DigestError(f"Artifact {artifact_id} missing member 'edition.json'")
                if (
                    edition.get("demo", True)
                    or not edition.get("entries")
                    or "story_history" in edition
                    or edition.get("date") in by_date
                ):
                    continue
                by_date[date_str] = legacy_records(edition, members.get("candidates.json", []))
            except (
                DigestError,
                subprocess.CalledProcessError,
                subprocess.TimeoutExpired,
            ):
                continue

    return _dedupe_rows([row for day_rows in by_date.values() for row in day_rows])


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
    "StoryIndex",
    "legacy_records",
    "previous",
    "record",
    "restore",
    "write_history_file",
]
