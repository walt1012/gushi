"""Configured query sets for the public-source search pipeline."""

import json

from gushi.common.constants import REPO_ROOT

QUERIES = json.loads((REPO_ROOT / "search_queries.json").read_text(encoding="utf-8"))
