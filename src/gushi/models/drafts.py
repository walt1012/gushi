"""Draft data model and editorial processing.

Backward-compatible re-export layer.  Implementation lives in:

* ``gushi.models.draft``        -- ``Draft`` dataclass
* ``gushi.services.editorial``  -- business logic (prepare_drafts, draft_stories, ...)
* ``gushi.services.editorial_client`` -- HTTP client (drafts_from_chat, rate limiting, ...)
"""

from __future__ import annotations

import requests

from gushi.config import DEFAULT_GEMINI_MODELS
from gushi.models.draft import Draft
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
from gushi.utils import post_with_activity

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
