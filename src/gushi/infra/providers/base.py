"""Shared base class for LLM-backed model providers."""

from __future__ import annotations

import json
import re
from time import sleep
from typing import Any
from urllib.parse import urlsplit

import requests

from gushi.infra.config import (
    CONNECT_TIMEOUT,
    TIMEOUT_FAILURE_THRESHOLD,
    USER_AGENT,
)
from gushi.infra.utils import (
    RequestTimeout,
    clean,
    post_with_timeout,
    public_url,
    strip_code_fences,
)
from gushi.infra.utils.ratelimit import shared_rate_limiter


class BaseProvider:
    """Base class for an LLM-backed model provider."""

    ENDPOINT: str = ""
    MODEL: str = ""
    PROVIDER_NAME: str = ""
    # Stop after N consecutive timeouts (default 3, matching other errors)
    TIMEOUT_FAILURE_THRESHOLD: int = TIMEOUT_FAILURE_THRESHOLD
    # Number of retries for transient errors (timeout / 5xx)
    MAX_RETRIES: int = 1

    def __init__(self, key: str, *, max_total: float = 120.0) -> None:
        self.key = key
        # Business-level cap on total time for one request.
        self.max_total = max_total
        self.failures = 0
        self.stopped = False
        self.stats: dict[str, dict[str, int]] = {}
        self.last_error = ""
        self.last_finish_reason = ""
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

    def _parse_history_results(self, content: str | dict | Any) -> list[dict[str, Any]]:
        try:
            if isinstance(content, dict):
                parsed = content
            elif isinstance(content, str):
                parsed = json.loads(strip_code_fences(content))
            else:
                return []
        except (json.JSONDecodeError, TypeError):
            return []

        items = parsed.get("events", []) if isinstance(parsed, dict) else parsed
        if not isinstance(items, list):
            return []

        results: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            year = item.get("year")
            if isinstance(year, bool):
                continue
            if isinstance(year, str) and re.fullmatch(r"-?\d{1,4}", year.strip()):
                year = int(year)
            if not isinstance(year, int) or year == 0:
                continue
            event = clean(item.get("event"))
            if event:
                results.append({"year": year, "event": event})
        return results

    def _parse_results(self, content: str, channel: str = "web") -> list[dict[str, Any]]:
        if channel == "history":
            return self._parse_history_results(content)
        if not isinstance(content, str):
            self.last_error = (
                f"model returned non-text content (finish_reason={self.last_finish_reason or 'unknown'})"
            )
            return []

        text = strip_code_fences(content)

        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as error:
            match = re.search(r"[\[{].*[\]}]", text, re.DOTALL)
            context = (
                f"finish_reason={self.last_finish_reason or 'unknown'}, "
                f"chars={len(text)}, {error}"
            )
            if not match:
                self.last_error = f"invalid model JSON ({context}): {text[:120]!r}"
                return []
            try:
                parsed = json.loads(match.group(0))
            except json.JSONDecodeError:
                self.last_error = f"invalid model JSON ({context}): {text[:120]!r}"
                return []

        if isinstance(parsed, list):
            items = parsed
        elif isinstance(parsed, dict):
            items = parsed.get("results", parsed.get("items", []))
        else:
            items = []

        results: list[dict[str, Any]] = []
        if isinstance(items, list):
            for item in items:
                if not isinstance(item, dict):
                    continue
                url = public_url(item.get("url", ""))
                if not url:
                    continue
                host = urlsplit(url).hostname
                source = clean(item.get("source")) or host
                results.append(
                    {
                        "url": url,
                        "host": host,
                        "source": source,
                        "title": clean(item.get("title"))[:140],
                        "text": clean(item.get("text") or item.get("snippet"))[:500],
                        "published_on": clean(item.get("published_on"))[:10],
                        "feed": clean(item.get("feed")) or source,
                        "detail": clean(item.get("detail")) or "search_snippet",
                    }
                )
        return results

    def _query_payload(self, channel: str, query: str, system_prompt: str | None) -> dict[str, Any]:
        """Build this provider's payload. Subclasses can override for custom APIs."""
        return self._make_payload(self.MODEL, system_prompt or "", query)

    def _parse_query_success(
        self, response: requests.Response, channel: str, stats: dict
    ) -> list[dict[str, Any]]:
        """Parse a successful response and update stats. Subclasses can override."""
        content = self._parse_response(response)
        results = self._parse_results(content, channel)
        if results:
            self.last_error = ""
        elif not self.last_error:
            self.last_error = (
                f"model returned no usable results (length={len(content or '')}, "
                f"finish_reason={self.last_finish_reason or 'unknown'})"
            )
        stats["hits"] += len(results)
        self.failures = 0
        self._rate_limiter_record(success=True)
        return results

    def query(
        self, channel: str, query: str, system_prompt: str | None = None
    ) -> list[dict[str, Any]]:
        return self.post_query(
            channel,
            self._query_payload(channel, query, system_prompt),
            self._parse_query_success,
        )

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

    def _rate_limit_check(self, channel: str, stats: dict) -> bool:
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
        stats: dict,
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
            status_code = getattr(response, "status_code", 0)
            try:
                status_code = int(status_code)
            except (TypeError, ValueError):
                status_code = 0
            if status_code == 429:
                self._handle_429(response, stats)
                return []
            if status_code in (401, 403):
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

    def _handle_429(self, response, stats: dict) -> None:
        retry_after = response.headers.get("Retry-After", "")
        self.last_error = "HTTP 429 rate limited"
        self._rate_limiter_record(success=False, retry_after=retry_after)
        self._rate_limited = True
        self.failures += 1
        stats["errors"] = stats.get("errors", 0) + 1

    def _handle_auth_error(self, status_code: int, stats: dict) -> None:
        self.last_error = f"HTTP {status_code} auth error"
        self.stopped = True
        self.failures += 1
        stats["errors"] = stats.get("errors", 0) + 1
        self._rate_limiter_record(success=False)

    def _handle_timeout(self, stats: dict, reason: str = "timeout") -> None:
        self.last_error = f"timeout: {reason}"
        self.failures += 1
        stats["errors"] = stats.get("errors", 0) + 1
        self._rate_limiter_record(success=False)
        self.stopped |= self.failures >= self.TIMEOUT_FAILURE_THRESHOLD

    def _handle_request_error(self, error, stats: dict) -> None:
        self.failures += 1
        stats["errors"] = stats.get("errors", 0) + 1
        response = getattr(error, "response", None)
        status = getattr(response, "status_code", None)
        self.last_error = f"{type(error).__name__} (HTTP {status})"
        self._rate_limiter_record(
            success=False,
            retry_after=getattr(response, "headers", {}).get("Retry-After", "")
            if response is not None
            else "",
        )
        self.stopped |= self.failures >= self.TIMEOUT_FAILURE_THRESHOLD


def check_response_status(response, rate_limiter_record) -> tuple[bool, str | None]:
    """Check HTTP response status code and record rate-limiter outcome.

    Returns ``(should_continue, error_message)``.  When ``should_continue`` is
    ``False`` the caller should abort and return its error sentinel (``[]`` or
    ``(None, error_message)`` depending on its own convention).
    """
    status_code = getattr(response, "status_code", 0)
    try:
        status_code = int(status_code)
    except (TypeError, ValueError):
        status_code = 0
    if status_code == 429:
        retry_after = response.headers.get("Retry-After", "")
        rate_limiter_record(success=False, retry_after=retry_after)
        return False, "HTTP 429 rate limited"
    if status_code in (401, 403):
        rate_limiter_record(success=False)
        return False, f"HTTP {status_code}"
    if status_code >= 400:
        rate_limiter_record(success=False)
        return False, f"HTTP {status_code}"
    rate_limiter_record(success=True)
    return True, ""
