"""Provider error classification and fallback policy (adapted from nanobot)."""

from __future__ import annotations

import re

FALLBACK_ERROR_KINDS = frozenset(
    {
        "timeout",
        "connection",
        "server",
        "rate_limit",
        "overloaded",
        "auth",
        "empty",
    }
)


def fallback_error_kind(provider) -> str:
    """Return a normalized error kind for a provider, if it recorded one."""
    kind = getattr(provider, "error_kind", "")
    return kind if isinstance(kind, str) else ""


def strip_attempt_prefix(error: str) -> str:
    """Remove the ``attempt N/M:`` prefix added by provider retry aggregation."""
    return re.sub(r"^attempt \d+/\d+:\s*", "", error)


def should_fallback(provider, *, fallback_on_empty: bool = False) -> bool:
    """Decide whether a failed provider permits trying the next one.

    Mirrors nanobot's fallback policy: transport, rate-limit, server, auth and
    empty responses are retryable on another provider; invalid-request errors
    are not.
    """
    if provider is None:
        return True
    if getattr(provider, "stopped", False):
        return True
    if fallback_on_empty:
        return True
    return fallback_error_kind(provider) in FALLBACK_ERROR_KINDS


__all__ = [
    "FALLBACK_ERROR_KINDS",
    "fallback_error_kind",
    "should_fallback",
    "strip_attempt_prefix",
]
