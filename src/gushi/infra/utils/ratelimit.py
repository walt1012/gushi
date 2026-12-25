"""Per-endpoint rate limiter for free-tier LLM APIs.

Tracks request timestamps within a rolling 60-second window and enforces
a minimum interval between requests to stay under RPM quotas.

Usage::

    limiter = RateLimiter(max_rpm=10, min_interval=6.0)
    wait = limiter.acquire()          # seconds to sleep before request
    if wait > 0:
        sleep(wait)
    limiter.record(success=True)      # after the request completes
    # on 429:
    limiter.record(success=False, retry_after="30")
"""

from __future__ import annotations

from threading import Lock
from time import monotonic

from gushi.infra.config import MAX_RETRY_AFTER_SECONDS, RATE_LIMIT_BACKOFF

_SHARED_LIMITERS: dict[str, RateLimiter] = {}
_SHARED_LOCK = Lock()


def shared_rate_limiter(key: str, max_rpm: int, min_interval: float = 0.0) -> RateLimiter:
    """Return a process-wide rate limiter for ``key`` (created on first use)."""
    with _SHARED_LOCK:
        limiter = _SHARED_LIMITERS.get(key)
        if limiter is None:
            limiter = RateLimiter(max_rpm=max_rpm, min_interval=min_interval)
            _SHARED_LIMITERS[key] = limiter
        return limiter


def reset_shared_rate_limiters() -> None:
    """Clear all shared rate limiters (for testing)."""
    with _SHARED_LOCK:
        _SHARED_LIMITERS.clear()


class RateLimiter:
    """Token-bucket style rate limiter keyed per endpoint.

    Enforces two constraints simultaneously:
    1. Rolling 60-second request count (RPM)
    2. Minimum wall-clock interval between consecutive requests
    """

    def __init__(self, max_rpm: int, min_interval: float = 0.0) -> None:
        if max_rpm <= 0:
            raise ValueError("max_rpm must be positive")
        self.max_rpm = max_rpm
        self.min_interval = min_interval
        self._timestamps: list[float] = []
        self._last_request = 0.0
        self._cooldown_until = 0.0

    def acquire(self) -> float:
        """Return seconds to sleep before sending the next request.

        Returns 0.0 if the request can proceed immediately.
        """
        now = monotonic()

        # Honour cooldown from a previous 429 / transient failure.
        if now < self._cooldown_until:
            return self._cooldown_until - now

        # Drop timestamps older than 60 seconds.
        cutoff = now - 60.0
        self._timestamps = [t for t in self._timestamps if t > cutoff]

        # RPM ceiling: if we already used max_rpm requests this minute,
        # wait until the oldest one expires.
        if len(self._timestamps) >= self.max_rpm:
            wait = 60.0 - (now - self._timestamps[0]) + 0.05
            return max(wait, 0.0)

        # Minimum interval between consecutive requests.
        if self._last_request > 0:
            elapsed = now - self._last_request
            if elapsed < self.min_interval:
                return self.min_interval - elapsed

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
        self._last_request = now

        if not success:
            delay = 0.0
            recent = sum(1 for t in self._timestamps if now - t < 60.0)
            if retry_after:
                try:
                    retry_after_str = str(retry_after)
                    if retry_after_str.isdecimal():
                        delay = min(int(retry_after_str), MAX_RETRY_AFTER_SECONDS)
                    else:
                        delay = RATE_LIMIT_BACKOFF[min(recent, len(RATE_LIMIT_BACKOFF) - 1)]
                except (TypeError, ValueError, AttributeError):
                    delay = RATE_LIMIT_BACKOFF[min(recent, len(RATE_LIMIT_BACKOFF) - 1)]
            else:
                delay = RATE_LIMIT_BACKOFF[min(recent, len(RATE_LIMIT_BACKOFF) - 1)]
            self._cooldown_until = now + delay

    def in_cooldown(self) -> bool:
        """True if the endpoint is currently cooling down after a failure."""
        return monotonic() < self._cooldown_until
