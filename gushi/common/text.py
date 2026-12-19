"""Shared text normalization helpers."""

import re


def clean(value: object) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def grams(text: str, n: int = 5) -> set[str]:
    text = re.sub(r"\W+", "", text)
    return {text[i : i + n] for i in range(len(text) - n + 1)}
