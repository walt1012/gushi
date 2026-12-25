"""Draft data model and editorial text cleaning."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class Draft:
    headline: str
    paragraphs: list[str]
    evidence: str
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
        term in output and term not in source
        for term in ("\u96ea\u591c", "\u6df1\u591c", "\u51cc\u6668", "\u6628\u665a", "\u4eca\u6668")
    ):
        return False
    for name in re.findall(r"[\u4e00-\u9fff]{2}(?:\u9547|\u4e61|\u8857\u9053)", output):
        if name.endswith(
            (
                "\u57ce\u4e61",
                "\u5bb6\u4e61",
                "\u8fd4\u4e61",
                "\u4e0b\u4e61",
                "\u8001\u4e61",
                "\u540c\u4e61",
                "\u57ce\u9547",
                "\u4e61\u9547",
            )
        ):
            continue
        if name not in source:
            return False
    return True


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


__all__ = ["Draft", "clean_draft_copy", "supported_details"]
