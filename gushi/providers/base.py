"""Shared base class for LLM-backed model providers."""

from __future__ import annotations

from time import sleep
from typing import Any, TypedDict

import requests

from gushi.config import (
    CONNECT_TIMEOUT,
    TIMEOUT_FAILURE_THRESHOLD,
    USER_AGENT,
)
from gushi.utils import RequestTimeout, post_with_timeout, response_status
from gushi.utils.ratelimit import shared_rate_limiter


class ProviderStats(TypedDict, total=False):
    """Per-channel request counters; ``error`` is added only in report copies."""

    calls: int
    hits: int
    errors: int
    error: str


def _error_kind_for_status(status: int | None, error: BaseException | None = None) -> str:
    """Classify a failed request from its HTTP status or transport error."""
    if isinstance(error, requests.ConnectionError):
        return "connection"
    if status == 429:
        return "rate_limit"
    if status in (401, 403):
        return "auth"
    if isinstance(status, int) and status >= 500:
        return "server"
    if isinstance(status, int) and 400 <= status < 500:
        return "invalid_request"
    return "connection"


class BaseProvider:
    """Base class for an LLM-backed model provider."""

    ENDPOINT: str = ""
    MODEL: str = ""
    PROVIDER_NAME: str = ""
    # Stop after N consecutive timeouts (default 3, matching other errors)
    TIMEOUT_FAILURE_THRESHOLD: int = TIMEOUT_FAILURE_THRESHOLD
    # Number of retries for transient errors (timeout / 5xx)
    MAX_RETRIES: int = 1

    def __init__(self, key: str, *, max_total: float = 120.0, retries: int | None = None) -> None:
        self.key = key
        # Business-level cap on total time for one request.
        self.max_total = max_total
        if retries is not None:
            self.MAX_RETRIES = retries
        self.failures = 0
        self.stopped = False
        self.stats: dict[str, ProviderStats] = {}
        self.last_error = ""
        self.last_finish_reason = ""
        self.error_kind = ""
        self._rate_limited = False
        self.session = requests.Session()
        # Process-wide per-endpoint rate limiter (shared with editorial calls)
        self._rate_limiter = shared_rate_limiter(self._limiter_key())

    def _limiter_key(self) -> str:
        return self.ENDPOINT or self.__class__.__name__

    def _rate_limiter_acquire(self) -> None:
        """Sleep if needed to stay under the endpoint's RPM quota."""
        wait = self._rate_limiter.acquire()
        if wait > 0:
            sleep(wait)

    def _rate_limiter_record(self, success: bool, retry_after: str | None = None) -> None:
        """Record request outcome for rate-limit tracking."""
        self._rate_limiter.record(success=success, retry_after=retry_after)

    def record_results(self, results: list[Any], stats: ProviderStats) -> list[Any]:
        """Record a successful parse outcome in stats and the rate limiter."""
        stats["hits"] = stats.get("hits", 0) + len(results)
        self.failures = 0
        self._rate_limiter_record(success=True)
        return results

    def _make_payload(self, model: str, system_prompt: str, query: str) -> dict[str, Any]:
        """Subclasses can override to customize request payload."""
        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": f"查询：{query}"})
        return {"model": model, "messages": messages}

    def _endpoint(self) -> str:
        """Return the request URL. Subclasses may derive it per model."""
        return self.ENDPOINT

    def _parse_response(self, response: requests.Response) -> str:
        """Extract content from response. Subclasses can override for non-OpenAI APIs."""
        data = response.json()
        choices = data.get("choices") if isinstance(data, dict) else None
        if not isinstance(choices, list) or not choices:
            self.last_finish_reason = ""
            return "{}"
        choice = choices[0] if isinstance(choices[0], dict) else {}
        self.last_finish_reason = str(choice.get("finish_reason") or "")
        message = choice.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        return content if isinstance(content, str) else "{}"

    def build_query_payload(
        self, channel: str, query: str, system_prompt: str | None
    ) -> dict[str, Any]:
        """Build this provider's payload. Subclasses can override for custom APIs."""
        return self._make_payload(self.MODEL, system_prompt or "", query)

    def post_query(
        self,
        channel: str,
        payload: dict[str, Any],
        parse_success,
        *,
        max_total: float | None = None,
    ) -> list[dict[str, Any]]:
        stats = self.stats.setdefault(channel, {"calls": 0, "hits": 0, "errors": 0})
        if not self._rate_limit_check(channel, stats):
            return []

        headers = {
            "Authorization": f"Bearer {self.key}",
            "User-Agent": USER_AGENT,
        }

        total_attempts = self.MAX_RETRIES + 1
        attempt_errors: list[str] = []
        self._rate_limited = False
        for attempt in range(total_attempts):
            results = self._execute_post(
                channel, payload, headers, stats, parse_success, max_total=max_total
            )
            if results:
                self.error_kind = ""
                return results
            if self.last_error:
                attempt_errors.append(f"attempt {attempt + 1}/{total_attempts}: {self.last_error}")
            if self.stopped:
                break
            if attempt < self.MAX_RETRIES:
                # Honour the cooldown / Retry-After from the rate limiter.
                self._rate_limiter_acquire()
                continue
            break
        if self._rate_limited:
            # 429 remains retryable, but once retries are exhausted the
            # provider is marked stopped so callers can fall back.
            self.stopped = True
        if attempt_errors:
            self.last_error = " | ".join(attempt_errors)
        return []

    def _rate_limit_check(self, channel: str, stats: ProviderStats) -> bool:
        """Enforce per-endpoint RPM quota. Returns True if request may proceed."""
        if self.stopped:
            return False
        self._rate_limiter_acquire()
        if self.stopped:
            return False
        stats["calls"] += 1
        return True

    def _execute_post(
        self,
        channel: str,
        payload: dict,
        headers: dict,
        stats: ProviderStats,
        parse_success,
        *,
        max_total: float | None = None,
    ) -> list[dict[str, Any]]:
        """POST with unified error handling. ``parse_success(response)`` extracts results."""
        try:
            response = post_with_timeout(
                self.session,
                self._endpoint(),
                json=payload,
                headers=headers,
                allow_redirects=False,
                max_total=max_total if max_total is not None else self.max_total,
                connect_timeout=CONNECT_TIMEOUT,
            )
            status_code = response_status(response)
            kind = _error_kind_for_status(status_code)
            if kind == "rate_limit":
                self._handle_429(response, stats)
                return []
            if kind == "auth":
                self._handle_auth_error(status_code, stats)
                return []
            response.raise_for_status()
            return parse_success(response, channel, stats)
        except RequestTimeout as error:
            self._handle_timeout(stats, str(error) or "activity timeout")
            return []
        except requests.Timeout as error:
            self._handle_timeout(stats, f"HTTP timeout: {error}")
            return []
        except (
            requests.RequestException,
            ValueError,
            KeyError,
            IndexError,
            TypeError,
            AttributeError,
        ) as error:
            self._handle_request_error(error, stats)
            return []

    def _record_failure(
        self,
        kind: str,
        message: str,
        stats: ProviderStats,
        *,
        retry_after: str | None = None,
    ) -> None:
        self.error_kind = kind
        self.last_error = message
        self.failures += 1
        stats["errors"] = stats.get("errors", 0) + 1
        self._rate_limiter_record(success=False, retry_after=retry_after)

    def _handle_429(self, response, stats: ProviderStats) -> None:
        self._record_failure(
            "rate_limit",
            "HTTP 429 rate limited",
            stats,
            retry_after=response.headers.get("Retry-After", ""),
        )
        self._rate_limited = True

    def _handle_auth_error(self, status_code: int, stats: ProviderStats) -> None:
        self._record_failure("auth", f"HTTP {status_code} auth error", stats)
        self.stopped = True

    def _handle_timeout(self, stats: ProviderStats, reason: str = "timeout") -> None:
        self._record_failure("timeout", f"timeout: {reason}", stats)
        self.stopped |= self.failures >= self.TIMEOUT_FAILURE_THRESHOLD

    def _handle_request_error(self, error, stats: ProviderStats) -> None:
        response = getattr(error, "response", None)
        status = getattr(response, "status_code", None)
        retry_after = (
            getattr(response, "headers", {}).get("Retry-After", "") if response is not None else ""
        )
        self._record_failure(
            _error_kind_for_status(status, error),
            f"{type(error).__name__} (HTTP {status})",
            stats,
            retry_after=retry_after,
        )
        self.stopped |= self.failures >= self.TIMEOUT_FAILURE_THRESHOLD
