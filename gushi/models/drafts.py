"""Draft data model and editorial text cleaning."""

from __future__ import annotations

import re
from typing import TypedDict

from gushi.config import NON_PLACE_NAMES


class DraftRequired(TypedDict):
    headline: str
    paragraphs: list[str]
    evidence: str


class Draft(DraftRequired, total=False):
    """An accepted editorial draft with the provider that produced it."""

    provider: str
    model: str


def supported_details(headline: str, paragraphs: list[str], report: dict) -> bool:
    """Reject drafts that introduce numbers or place names absent from the source."""
    source = report["headline"] + " " + report["body"]
    output = " ".join([headline, *paragraphs])
    number = r"\d+(?:\.\d+)?"
    if set(re.findall(number, output)) - set(re.findall(number, source)):
        return False
    if any(
        term in output and term not in source for term in ("雪夜", "深夜", "凌晨", "昨晚", "今晨")
    ):
        return False
    for name in re.findall(r"[\u4e00-\u9fff]{2}(?:镇|乡|街道)", output):
        if name.endswith(tuple(NON_PLACE_NAMES)):
            continue
        if name not in source:
            return False
    return True


def clean_draft_copy(text: str, source: str) -> str:
    """Clean model-generated draft copy: fix quotes, drop registration boilerplate."""

    def quote(match):
        words = match[1]
        return f"“{words}”" if words in source else words

    text = re.sub(r'[“"]([^“”"]{1,300})[”"]', quote, text)
    text = re.sub(r"说：(?=[^“])", "说，", text)
    return re.sub(
        r"(^|(?<=。))[^。]*(?:注册地址|统一社会信用代码|注册资本|财务冲击)[^。]*(?:。|$)",
        "",
        text,
    ).strip()


__all__ = ["Draft", "clean_draft_copy", "supported_details"]
