"""Shared base class for LLM-backed model providers."""

from __future__ import annotations

import json
import re
from time import monotonic, sleep
from typing import Any, Protocol
from urllib.parse import urlsplit

import requests

from gushi.infra.config import CONNECT_TIMEOUT as _CFG_CONNECT_TIMEOUT
from gushi.infra.config import MAX_CALLS as _CFG_MAX_CALLS
from gushi.infra.config import MAX_SECONDS as _CFG_MAX_SECONDS
from gushi.infra.config import RATE_LIMIT_BACKOFF, USER_AGENT
from gushi.infra.config import TIMEOUT_FAILURE_THRESHOLD as _CFG_TIMEOUT_FAILURE_THRESHOLD
from gushi.infra.utils import (
    ActivityTimeout,
    RateLimiter,
    clean,
    post_with_activity,
    public_url,
)

# Shared constants for all providers
MAX_CALLS = _CFG_MAX_CALLS
MAX_SECONDS = _CFG_MAX_SECONDS

# Stricter timeouts for GitHub Actions environment
CONNECT_TIMEOUT = _CFG_CONNECT_TIMEOUT


class Provider(Protocol):
    """Abstract interface for a model provider.

    All providers (Qianfan, Groq, Kilo, OpenRouter, Cloudflare) must satisfy
    this contract so the pipeline can swap or add providers without change.
    """

    key: str
    stopped: bool
    calls: int
    failures: int
    stats: dict[str, dict[str, int]]
    session: requests.Session

    def query(
        self, channel: str, query: str, system_prompt: str | None = None
    ) -> list[dict[str, Any]]: ...
    def reports(self) -> list[tuple[str, str]]: ...


class BaseProvider:
    """Base class for an LLM-backed model provider."""

    ENDPOINT: str = ""
    MODELS: tuple[str, ...] = ()
    DEFAULT_MODEL: str = ""
    PROVIDER_NAME: str = ""
    RATE_LIMIT: dict[str, float] = {"max_rpm": 10, "min_interval": 6.0}
    # Override in subclass if different connect timeout needed
    CONNECT_TIMEOUT: float = CONNECT_TIMEOUT
    # Stop after N consecutive timeouts (default 3, matching other errors)
    TIMEOUT_FAILURE_THRESHOLD: int = _CFG_TIMEOUT_FAILURE_THRESHOLD
    # Number of retries for transient errors (timeout / 5xx)
    MAX_RETRIES: int = 1
    # Activity-aware POST timeout (seconds)
    MAX_TOTAL: float = 120.0
    IDLE_TIMEOUT: float = 10.0

    def __init__(self, key: str) -> None:
        self.key = key
        self.started = monotonic()
        self.calls = 0
        self.failures = 0
        self.stopped = not key
        self.stats: dict[str, dict[str, int]] = {}
        self.last_error = ""
        self.session = requests.Session()
        self.model_index = 0
        # Per-endpoint rate limiter (free-tier RPM quotas)
        self._rate_limiter = RateLimiter(
            max_rpm=int(self.RATE_LIMIT["max_rpm"]),
            min_interval=float(self.RATE_LIMIT["min_interval"]),
        )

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

    def _make_payload(self, model: str, system_prompt: str, query: str) -> dict[str, Any]:
        """Subclasses can override to customize request payload."""
        return {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"查询：{query}"},
            ],
        }

    def _endpoint(self) -> str:
        """Return the request URL. Subclasses may derive it per model."""
        return self.ENDPOINT

    def _parse_response(self, response: requests.Response) -> str:
        """Extract content from response. Subclasses can override for non-OpenAI APIs."""
        data = response.json()
        choices = data.get("choices") if isinstance(data, dict) else None
        if not isinstance(choices, list) or not choices:
            return "{}"
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        return content if isinstance(content, str) else "{}"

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
        if not isinstance(content, str):
            self.last_error = "model returned non-text content"
            return []

        text = content.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            text = "\n".join(lines).strip()

        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as error:
            match = re.search(r"[\[{].*[\]}]", text, re.DOTALL)
            if not match:
                self.last_error = f"invalid model JSON ({error}): {text[:200]!r}"
                return []
            try:
                parsed = json.loads(match.group(0))
            except json.JSONDecodeError:
                self.last_error = f"invalid model JSON ({error}): {text[:200]!r}"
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

    def query(
        self, channel: str, query: str, system_prompt: str | None = None
    ) -> list[dict[str, Any]]:
        stats = self.stats.setdefault(channel, {"calls": 0, "hits": 0, "errors": 0})
        if not self._rate_limit_check(channel, stats):
            return []

        resolved_prompt = system_prompt or ""
        model = self._current_model()
        payload = self._make_payload(model, resolved_prompt, query)

        def parse_success(
            response, channel: str, started: float, stats: dict
        ) -> list[dict[str, Any]]:
            content = self._parse_response(response)
            results = self._parse_results(content, channel)
            if results:
                self.last_error = ""
            elif not self.last_error:
                self.last_error = f"model returned no usable results (length={len(content or '')})"
            stats["hits"] += len(results)
            self.failures = 0
            self._rate_limiter_record(success=True)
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
                sleep(
                    RATE_LIMIT_BACKOFF[min(max(self.failures - 1, 0), len(RATE_LIMIT_BACKOFF) - 1)]
                )
                continue
            self._next_model()
            return []
        return []

    def _rate_limit_check(self, channel: str, stats: dict) -> bool:
        """Enforce per-endpoint RPM quota and call budget. Returns True if request may proceed."""
        if self.stopped or self.calls >= MAX_CALLS or monotonic() - self.started >= MAX_SECONDS:
            return False
        self._rate_limiter_acquire()
        if self.stopped or self.calls >= MAX_CALLS:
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
                self._endpoint(),
                json=payload,
                headers=headers,
                allow_redirects=False,
                max_total=self.MAX_TOTAL,
                idle_timeout=self.IDLE_TIMEOUT,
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
        except (
            requests.RequestException,
            ValueError,
            KeyError,
            IndexError,
            TypeError,
            AttributeError,
        ) as error:
            self._handle_request_error(error, channel, started, stats)
            return []

    def _handle_429(self, response, channel: str, started: float, stats: dict) -> None:
        retry_after = response.headers.get("Retry-After", "")
        self.last_error = f"HTTP 429 rate limited (Retry-After={retry_after!r})"
        self._rate_limiter_record(success=False, retry_after=retry_after)
        self.stopped = True
        self.failures += 1
        stats["errors"] = stats.get("errors", 0) + 1

    def _handle_auth_error(
        self, status_code: int, channel: str, started: float, stats: dict
    ) -> None:
        self.last_error = f"HTTP {status_code} auth error"
        self.stopped = True
        self.failures += 1
        stats["errors"] = stats.get("errors", 0) + 1
        self._rate_limiter_record(success=False)

    def _handle_timeout(self, channel: str, started: float, stats: dict) -> None:
        self.last_error = "request timed out"
        self.failures += 1
        stats["errors"] = stats.get("errors", 0) + 1
        self._rate_limiter_record(success=False)
        self.stopped |= self.failures >= self.TIMEOUT_FAILURE_THRESHOLD

    def _handle_request_error(self, error, channel: str, started: float, stats: dict) -> None:
        self.failures += 1
        stats["errors"] = stats.get("errors", 0) + 1
        response = getattr(error, "response", None)
        status = getattr(response, "status_code", None)
        body = ""
        if response is not None:
            try:
                body = response.text[:200]
            except Exception:
                body = "<unreadable>"
        self.last_error = f"{type(error).__name__} (HTTP {status}) {body}"
        self._rate_limiter_record(
            success=False,
            retry_after=getattr(response, "headers", {}).get("Retry-After", "")
            if response is not None
            else "",
        )
        self.stopped |= self.failures >= self.TIMEOUT_FAILURE_THRESHOLD

    def reports(self) -> list[tuple[str, str]]:
        provider = self.PROVIDER_NAME or self.__class__.__name__
        return [
            (
                f"{provider} {k}",
                f"{v.get('calls', 0)} queries · {v.get('hits', 0)} hits · {v.get('errors', 0)} errors",
            )
            for k, v in self.stats.items()
        ]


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
        try:
            body = response.text[:200]
        except Exception:
            body = "<unreadable>"
        return False, f"HTTP {status_code}: {body}"
    rate_limiter_record(success=True)
    return True, ""
