"""Parse dates from free-form Chinese and numeric text."""

from __future__ import annotations

import re
from datetime import date

_DATE_RE = re.compile(r"(?<!\d)(\d{4})[-/年.](\d{1,2})[-/月.](\d{1,2})(?!\d)")


def parse_date(value: str | None) -> date | None:
    """Return the first YYYY-MM-DD style date found in text, if valid."""
    match = _DATE_RE.search(value or "")
    if not match:
        return None
    try:
        return date(*(int(part) for part in match.groups()))
    except ValueError:
        return None
