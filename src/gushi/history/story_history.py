"""Compare selected public stories and restore earlier editions from Actions."""

import json
import os
import subprocess
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from typing import Any
from zipfile import ZipFile

from bs4 import BeautifulSoup

from gushi.models.history import StoryIndex, legacy_records, previous
from gushi.search import grams
from gushi.utils import canonical_url, normalized, title_key

WINDOW = 30
FILENAME = "story-history.json"
MIN_PASSAGE_WORDS = 20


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
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    api = f"repos/{repository}/actions"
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
    default_branch = os.environ.get("DEFAULT_BRANCH", "main")
    rows = restore(today, default_branch)
    # Atomic write to avoid race conditions in concurrent workflow runs
    import tempfile
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=".", delete=False, suffix=".tmp"
    ) as tmp:
        json.dump(rows, tmp, ensure_ascii=False)
        tmp_path = tmp.name
    Path(tmp_path).rename(FILENAME)
    print(f"Restored {len(rows)} selected stories.")
