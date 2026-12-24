"""Draft data model and editorial text cleaning.

``Draft`` dataclass and ``clean_draft_copy`` live here.  Editorial business
logic (``prepare_drafts``, ``draft_stories``, ...) lives in
``gushi.services.editorial``; the HTTP client (``drafts_from_chat``) lives in
``gushi.services.editorial_client``.  Those are re-exported for backward
compatibility.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import requests

from gushi.infra.config import DEFAULT_GEMINI_MODELS
from gushi.infra.utils import post_with_activity


@dataclass
class Draft:
    headline: str
    paragraphs: list[str]
    evidence: str
    provider: str
    model: str


def clean_draft_copy(text: str, source: str) -> str:
    """Clean model-generated draft copy: fix quotes, drop registration boilerplate."""

    def quote(match):
        words = match[1]
        return f"\u201c{words}\u201d" if words in source else words

    text = re.sub(r'[\u201c"]([^\u201c\u201d"]{1,300})[\u201d"]', quote, text)
    text = re.sub(r"\u8bf4\uff1a(?=[^\u201c])", "\u8bf4\uff0c", text)
    return re.sub(
        r"(^|(?<=\u3002))[^\u3002]*(?:\u6ce8\u518c\u5730\u5740|\u7edf\u4e00\u793e\u4f1a\u4fe1\u7528\u4ee3\u7801|\u6ce8\u518c\u8d44\u672c|\u8d22\u52a1\u51b2\u51fb)[^\u3002]*(?:\u3002|$)",
        "",
        text,
    ).strip()


from gushi.services.editorial import (  # noqa: E402
    configured_models,
    draft_stories,
    editorial_models,
    prepare_drafts,
    supported_details,
)
from gushi.services.editorial_client import (  # noqa: E402
    drafts_from_chat,
    reset_rate_limiters,
)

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
