"""Load source lists and inbox data from JSON files."""

import json
from pathlib import Path

from gushi.infra.utils.exceptions import InvalidListFormat
from gushi.models.notices import submitted_lead as _submitted_lead

ASSETS = Path(__file__).resolve().parent.parent.parent.parent / "assets"


def load_sources(path: Path | None = None) -> list[dict]:
    """Load source list from assets/sources.json."""
    if path is None:
        path = ASSETS / "sources.json"
    return load_list(path)


def load_list(path: Path) -> list[dict]:
    """Load and validate a JSON list file."""
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, list) or not all(isinstance(row, dict) for row in value):
        raise InvalidListFormat(path.name)
    return value


submitted_lead = _submitted_lead

__all__ = [
    "load_list",
    "load_sources",
    "submitted_lead",
]
