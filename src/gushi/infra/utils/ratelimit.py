"""Per-endpoint cooldown tracker for LLM API calls.

After a failed request (429/5xx/timeout) the next request waits until the
cooldown expires, using ``Retry-After`` or exponential backoff.
"""

from __future__ import annotations

from threading import Lock
from time import monotonic

from gushi.infra.config import MAX_RETRY_AFTER_SECONDS, RATE_LIMIT_BACKOFF

_SHARED_LIMITERS: dict[str, RateLimiter] = {}
_SHARED_LOCK = Lock()


def shared_rate_limiter(key: str) -> RateLimiter:
    """Return a process-wide rate limiter for ``key`` (created on first use)."""
    with _SHARED_LOCK:
        limiter = _SHARED_LIMITERS.get(key)
        if limiter is None:
            limiter = RateLimiter()
            _SHARED_LIMITERS[key] = limiter
        return limiter


def reset_shared_rate_limiters() -> None:
    """Clear all shared rate limiters (for testing)."""
    with _SHARED_LOCK:
        _SHARED_LIMITERS.clear()


class RateLimiter:
    """Cooldown tracker for a single endpoint."""

    def __init__(self) -> None:
        self._timestamps: list[float] = []
        self._cooldown_until = 0.0

    def acquire(self) -> float:
        """Return seconds to sleep before sending the next request.

        Returns 0.0 if the request can proceed immediately.
        """
        now = monotonic()
        if now < self._cooldown_until:
            return self._cooldown_until - now
        return 0.0

    def record(self, success: bool = True, retry_after: str | None = None) -> None:
        """Record a completed request.

        Parameters
        ----------
        success:
            False when the server returned 429 / 5xx / timeout, which may
            trigger a cooldown based on *retry_after*.
        retry_after:
            Value of the ``Retry-After`` response header (seconds), if any.
        """
        now = monotonic()
        self._timestamps.append(now)

        if not success:
            recent = sum(1 for t in self._timestamps if now - t < 60.0)
            delay = RATE_LIMIT_BACKOFF[min(recent, len(RATE_LIMIT_BACKOFF) - 1)]
            if retry_after:
                retry_after_str = str(retry_after)
                if retry_after_str.isdecimal():
                    delay = min(int(retry_after_str), MAX_RETRY_AFTER_SECONDS)
            self._cooldown_until = now + delay

    def in_cooldown(self) -> bool:
        """True if the endpoint is currently cooling down after a failure."""
        return monotonic() < self._cooldown_until
