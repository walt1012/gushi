"""Draft data model."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Draft:
    headline: str
    paragraphs: list[str]
    evidence: str
    provider: str
    model: str
