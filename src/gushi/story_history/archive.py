"""Compare selected public stories and restore earlier editions from Actions."""

import json
import os
import subprocess
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

WINDOW = 30
FILENAME = "story-history.json"
MIN_PASSAGE_WORDS = 20


def legacy_records(edition: dict, candidates: list[dict]) -> list[dict]:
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
                "copy": " ".join(
                    p.get_text() for p in section.select("p:not(.source)")
                )[:350],
            }
        )
    return result


def restore(day: date, branch: str) -> list[dict]:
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
    import tempfile

    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=".", delete=False, suffix=".tmp"
    ) as tmp:
        json.dump(rows, tmp, ensure_ascii=False)
        tmp_path = tmp.name
    Path(tmp_path).rename(FILENAME)
    print(f"Restored {len(rows)} selected stories.")
