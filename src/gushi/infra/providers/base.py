"""Shared base class for LLM-based search fallback providers."""

from __future__ import annotations

import json
import re
from datetime import datetime
from time import monotonic, sleep
from typing import Any, Protocol
from urllib.parse import urlsplit

import requests

from gushi.infra.config import (
    CHINA,
    HISTORY_SEARCH_SYSTEM_PROMPT,
    RATE_LIMIT_BACKOFF,
    RATE_LIMITS,
    SEARCH_SYSTEM_PROMPT,
    SITES,
    USER_AGENT,
)
from gushi.infra.config import CONNECT_TIMEOUT as _CFG_CONNECT_TIMEOUT
from gushi.infra.config import MAX_CALLS as _CFG_MAX_CALLS
from gushi.infra.config import MAX_SECONDS as _CFG_MAX_SECONDS
from gushi.infra.config import TIMEOUT_FAILURE_THRESHOLD as _CFG_TIMEOUT_FAILURE_THRESHOLD
from gushi.infra.utils import (
    ActivityTimeout,
    RateLimiter,
    clean,
    get_logger,
    post_with_activity,
    public_url,
)

# Shared constants for all search providers
MAX_CALLS = _CFG_MAX_CALLS
MAX_SECONDS = _CFG_MAX_SECONDS

# Stricter timeouts for GitHub Actions environment
CONNECT_TIMEOUT = _CFG_CONNECT_TIMEOUT


class SearchProvider(Protocol):
    """Abstract interface for a search provider.

    All search backends (Qianfan, Groq, Kilo, OpenRouter, ...) must satisfy
    this contract so the pipeline can swap or add providers without change.
    """

    key: str
    stopped: bool
    calls: int
    failures: int
    stats: dict[str, dict[str, int]]
    session: requests.Session

    def query(self, channel: str, query: str) -> list[dict[str, Any]]: ...
    def reports(self) -> list[tuple[str, str]]: ...


class BaseSearch:
    """Base class for an LLM-backed search provider."""

    ENDPOINT: str = ""
    MODELS: tuple[str, ...] = ()
    DEFAULT_MODEL: str = ""
    PROVIDER_NAME: str = ""
    # Override in subclass if different connect timeout needed
    CONNECT_TIMEOUT: float = CONNECT_TIMEOUT
    # Stop after N consecutive timeouts (default 3, matching other errors)
    TIMEOUT_FAILURE_THRESHOLD: int = _CFG_TIMEOUT_FAILURE_THRESHOLD
    # Number of retries for transient errors (timeout / 5xx)
    MAX_RETRIES: int = 1

    def __init__(self, key: str) -> None:
        self.key = key
        self.started = monotonic()
        self.calls = 0
        self.failures = 0
        self.stopped = not key
        self.stats: dict[str, dict[str, int]] = {}
        self.session = requests.Session()
        self.model_index = 0
        # Per-endpoint rate limiter (free-tier RPM quotas)
        rl_cfg = RATE_LIMITS.get(self.ENDPOINT, {"max_rpm": 10, "min_interval": 6.0})
        self._rate_limiter = RateLimiter(
            max_rpm=int(rl_cfg["max_rpm"]),
            min_interval=float(rl_cfg["min_interval"]),
        )
        self.logger = get_logger(self.PROVIDER_NAME or self.__class__.__name__)

    def _rate_limiter_acquire(self) -> None:
        """Sleep if needed to stay under the endpoint's RPM quota."""
        wait = self._rate_limiter.acquire()
        if wait > 0:
            sleep(wait)

    def _rate_limiter_record(self, success: bool, retry_after: str | None = None) -> None:
        """Record request outcome for rate-limit tracking."""
        self._rate_limiter.record(success=success, retry_after=retry_after)

    def _current_model(self) -> str:
        if not self.MODELS:
            return self.DEFAULT_MODEL
        return self.MODELS[self.model_index % len(self.MODELS)]

    def _next_model(self) -> None:
        self.model_index += 1

    def _site_hint(self, channel: str) -> str:
        if channel in SITES:
            return f" 只返回 {SITES[channel]} 域名下的页面。"
        return ""

    def _make_payload(self, model: str, system_prompt: str, query: str) -> dict[str, Any]:
        """Subclasses can override to customize request payload."""
        return {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"查询：{query}"},
            ],
        }

    def _parse_response(self, response: requests.Response) -> str:
        """Extract content from response. Subclasses can override for non-OpenAI APIs."""
        data = response.json()
        return data.get("choices", [{}])[0].get("message", {}).get("content", "{}")

    def _log_error(self, channel: str, error: Exception, elapsed: float, body: str) -> None:
        """Unified error logging. Subclasses can override for extra fields."""
        response = getattr(error, "response", None)
        code = getattr(response, "status_code", None) if response else None
        self.logger.error(
            "%s | %s | search_failed | code=%s | type=%s | elapsed=%.1fs | body=%r",
            self.PROVIDER_NAME,
            channel,
            code,
            type(error).__name__,
            elapsed,
            body,
        )

    def _log_info(self, channel: str, detail: str, elapsed: float) -> None:
        """Unified info logging for successful requests."""
        self.logger.info(
            "%s | %s | search_ok | %s | elapsed=%.1fs",
            self.PROVIDER_NAME,
            channel,
            detail,
            elapsed,
        )

    def _log_timeout(self, channel: str, failures: int) -> None:
        """Unified timeout logging."""
        self.logger.warning(
            "%s | %s | search_timeout | failures=%d",
            self.PROVIDER_NAME,
            channel,
            failures,
        )

    def _parse_history_results(self, content: str | dict | Any) -> list[dict[str, Any]]:
        try:
            if isinstance(content, dict):
                parsed = content
            elif isinstance(content, str):
                parsed = json.loads(content)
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

        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            match = re.search(r"\{.*\}", content, re.DOTALL)
            if match:
                try:
                    parsed = json.loads(match.group(0))
                except json.JSONDecodeError:
                    parsed = {}
            else:
                parsed = {}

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
                results.append(
                    {
                        "url": url,
                        "host": host,
                        "source": clean(item.get("source")) or host,
                        "title": clean(item.get("title"))[:140],
                        "text": clean(item.get("snippet"))[:500],
                        "published_on": clean(item.get("published_on"))[:10],
                    }
                )
        return results

    def query(
        self, channel: str, query: str, system_prompt: str | None = None
    ) -> list[dict[str, Any]]:
        stats = self.stats.setdefault(channel, {"calls": 0, "hits": 0, "errors": 0})
        if not self._rate_limit_check(channel, stats):
            return []

        site_hint = self._site_hint(channel)
        today = datetime.now(CHINA).date().isoformat()
        if system_prompt is not None:
            resolved_prompt = system_prompt
        elif channel == "history":
            resolved_prompt = HISTORY_SEARCH_SYSTEM_PROMPT
        else:
            resolved_prompt = SEARCH_SYSTEM_PROMPT.format(
                site_hint=site_hint, current_date=today
            )
        model = self._current_model()
        payload = self._make_payload(model, resolved_prompt, query)

        def parse_success(response, channel: str, started: float, stats: dict) -> list[dict[str, Any]]:
            content = self._parse_response(response)
            results = self._parse_results(content, channel)
            stats["hits"] += len(results)
            self.failures = 0
            self._rate_limiter_record(success=True)
            elapsed = monotonic() - started
            self._log_info(channel, f"{len(results)} hits", elapsed)
            return results

        headers = {
            "Authorization": f"Bearer {self.key}",
            "User-Agent": USER_AGENT,
        }

        for attempt in range(self.MAX_RETRIES + 1):
            started = monotonic()
            results = self._execute_post(channel, payload, headers, started, stats, parse_success)
            if results:
                return results
            if self.stopped:
                return []
            if attempt < self.MAX_RETRIES:
                sleep(RATE_LIMIT_BACKOFF[min(self.failures - 1, len(RATE_LIMIT_BACKOFF) - 1)])
                continue
            self._next_model()
            return []
        return []

    def _rate_limit_check(self, channel: str, stats: dict) -> bool:
        """Enforce per-endpoint RPM quota and call budget. Returns True if request may proceed."""
        self._rate_limiter_acquire()
        if self.stopped or self.calls >= MAX_CALLS or monotonic() - self.started >= MAX_SECONDS:
            return False
        self.calls += 1
        stats["calls"] += 1
        return True

    def _execute_post(
        self,
        channel: str,
        payload: dict,
        headers: dict,
        started: float,
        stats: dict,
        parse_success,
    ) -> list[dict[str, Any]]:
        """POST with unified error handling. ``parse_success(response)`` extracts results."""
        try:
            response = post_with_activity(
                self.session,
                self.ENDPOINT,
                json=payload,
                headers=headers,
                allow_redirects=False,
                max_total=120.0,
                idle_timeout=10.0,
                connect_timeout=self.CONNECT_TIMEOUT,
            )
            status_code = getattr(response, "status_code", 0)
            try:
                status_code = int(status_code)
            except (TypeError, ValueError):
                status_code = 0
            if status_code == 429:
                self._handle_429(response, channel, started, stats)
                return []
            if status_code in (401, 403):
                self._handle_auth_error(status_code, channel, started, stats)
                return []
            response.raise_for_status()
            return parse_success(response, channel, started, stats)
        except ActivityTimeout:
            self._handle_timeout(channel, started, stats)
            return []
        except requests.Timeout:
            self._handle_timeout(channel, started, stats)
            return []
        except (requests.RequestException, ValueError, KeyError, IndexError) as error:
            self._handle_request_error(error, channel, started, stats)
            return []

    def _handle_429(self, response, channel: str, started: float, stats: dict) -> None:
        retry_after = response.headers.get("Retry-After", "")
        self._rate_limiter_record(success=False, retry_after=retry_after)
        self.stopped = True
        self.failures += 1
        stats["errors"] = stats.get("errors", 0) + 1
        elapsed = monotonic() - started
        body = ""
        try:
            body = response.text[:200]
        except Exception:
            body = "<unreadable>"
        self._log_error(
            channel, error=Exception("429 rate limited"), elapsed=elapsed, body=body
        )

    def _handle_auth_error(self, status_code: int, channel: str, started: float, stats: dict) -> None:
        self.stopped = True
        self.failures += 1
        stats["errors"] = stats.get("errors", 0) + 1
        elapsed = monotonic() - started
        self._log_error(
            channel,
            error=Exception(f"HTTP {status_code}"),
            elapsed=elapsed,
            body="",
        )
        self._rate_limiter_record(success=False)

    def _handle_timeout(self, channel: str, started: float, stats: dict) -> None:
        self.failures += 1
        stats["errors"] = stats.get("errors", 0) + 1
        self._log_timeout(channel, self.failures)
        self._rate_limiter_record(success=False)
        self.stopped |= self.failures >= self.TIMEOUT_FAILURE_THRESHOLD

    def _handle_request_error(self, error, channel: str, started: float, stats: dict) -> None:
        self.failures += 1
        stats["errors"] = stats.get("errors", 0) + 1
        elapsed = monotonic() - started
        response = getattr(error, "response", None)
        body = ""
        if response is not None:
            try:
                body = response.text[:300]
            except Exception:
                body = "<unreadable>"
        self._log_error(channel, error, elapsed, body)
        self._rate_limiter_record(
            success=False,
            retry_after=getattr(response, "headers", {}).get("Retry-After", "")
            if response is not None
            else "",
        )
        if (
            response is not None
            and response.status_code in (502, 503, 504)
        ):
            # Retry logic for transient 5xx is handled by the caller's retry loop.
            pass
        self.stopped |= self.failures >= 3

    def reports(self) -> list[tuple[str, str]]:
        provider = self.PROVIDER_NAME or self.__class__.__name__
        return [
            (
                f"{provider} {k}",
                f"{v.get('calls', 0)} queries · {v.get('hits', 0)} hits · {v.get('errors', 0)} errors",
            )
            for k, v in self.stats.items()
        ]


def check_response_status(
    response, rate_limiter_record
) -> tuple[bool, str | None]:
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
        try:
            body = response.text[:200]
        except Exception:
            body = "<unreadable>"
        return False, f"HTTP {status_code}: {body}"
    rate_limiter_record(success=True)
    return True, ""

