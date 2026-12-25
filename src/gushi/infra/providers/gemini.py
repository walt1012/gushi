"""Google AI Studio (Gemini) provider configuration for editorial drafting."""

from typing import Any

GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
GEMINI_RATE_LIMIT = {"max_rpm": 12, "min_interval": 5.0}

# Editorial models offered by Google AI Studio.
DEFAULT_GEMINI_MODELS = ("gemini-3.8-flash",)


def apply_gemini_payload(payload: dict[str, Any], model: str) -> None:
    """Apply Gemini-specific request fields to a chat payload."""
    if model.startswith("gemini-"):
        payload["reasoning_effort"] = "medium" if "4-hydrogen" in model else "low"
