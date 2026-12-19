"""Restore the rolling story archive from successful GitHub Actions artifacts."""

import json
import os
import subprocess
import tempfile
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from bs4 import BeautifulSoup

from gushi.common.constants import CHINA
from gushi.digest.history import FILENAME, WINDOW


def legacy_records(edition: dict, candidates: list[dict]) -> list[dict]:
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
    api = f"repos/{os.environ['GITHUB_REPOSITORY']}/actions"
    by_date = {}
    for run in sorted(runs, key=lambda row: row["createdAt"], reverse=True):
        if run["event"] not in {"schedule", "workflow_dispatch"}:
            continue
        created = datetime.fromisoformat(run["createdAt"]).astimezone(CHINA)
        if str(created.date()) in by_date:
            continue
        run_id = run["databaseId"]
        artifacts = json.loads(gh("api", f"{api}/runs/{run_id}/artifacts?per_page=100"))[
            "artifacts"
        ]
        available = [artifact for artifact in artifacts if not artifact["expired"]]
        for prefix in ("gushi-stories-", "gushi-digest-"):
            matches = [
                artifact
                for artifact in available
                if artifact["name"].startswith(f"{prefix}{run_id}-")
            ]
            if not matches:
                continue
            artifact = max(matches, key=lambda item: item["id"])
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


def main() -> None:
    today = datetime.now(CHINA).date()
    rows = restore(today, os.environ["DEFAULT_BRANCH"])
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=".", delete=False, suffix=".tmp"
    ) as tmp:
        json.dump(rows, tmp, ensure_ascii=False)
        tmp_path = tmp.name
    Path(tmp_path).rename(FILENAME)
    print(f"Restored {len(rows)} selected stories.")


if __name__ == "__main__":
    main()
