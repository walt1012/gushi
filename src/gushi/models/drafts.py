"""Draft data model and editorial processing.

``Draft`` dataclass lives here.  Editorial business logic lives in
``gushi.services.editorial``; the HTTP client in
``gushi.services.editorial_client``.  This module re-exports them for
backward compatibility.
"""

from __future__ import annotations

from dataclasses import dataclass

import requests

from gushi.infra.config import DEFAULT_GEMINI_MODELS
from gushi.infra.utils import post_with_activity
from gushi.services.editorial import (
    clean_draft_copy,
    configured_models,
    draft_stories,
    editorial_models,
    prepare_drafts,
    supported_details,
)
from gushi.services.editorial_client import (
    drafts_from_chat,
    reset_rate_limiters,
)


@dataclass
class Draft:
    headline: str
    paragraphs: list[str]
    evidence: str
    provider: str
    model: str


__all__ = [
    "Draft",
    "DEFAULT_GEMINI_MODELS",
    "configured_models",
    "editorial_models",
    "prepare_drafts",
    "draft_stories",
    "drafts_from_chat",
    "supported_details",
    "clean_draft_copy",
    "reset_rate_limiters",
    "requests",
    "post_with_activity",
]
