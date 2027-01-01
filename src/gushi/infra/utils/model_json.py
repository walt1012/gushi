"""Shared helper for parsing JSON emitted by language models."""

from __future__ import annotations

import json
import re
from typing import Any

from gushi.infra.utils.http import strip_code_fences


def load_model_json(content: Any) -> Any:
    """Parse JSON from model output, tolerating code fences and surrounding prose."""
    if not isinstance(content, str):
        raise TypeError("model content is not text")
    text = strip_code_fences(content)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"[\[{].*[\]}]", text, re.DOTALL)
        if not match:
            raise
        return json.loads(match.group(0))
