"""Editorial draft API client (HTTP, rate limiting, response parsing)."""

from __future__ import annotations

import json
from time import sleep

import requests

from gushi.infra.config import (
    EDITORIAL_CONNECT_TIMEOUT,
    EDITORIAL_IDLE_TIMEOUT_SECONDS,
    EDITORIAL_PER_REQUEST_TOTAL_SECONDS,
    EVIDENCE_LEN_MAX,
    EVIDENCE_LEN_MIN,
    HEADLINE_LEN_MAX,
    HEADLINE_LEN_MIN,
    PARAGRAPH_LEN_MAX,
    PARAGRAPHS_MAX,
    PARAGRAPHS_MIN,
    RATE_LIMITS,
)
from gushi.infra.utils import (
    ActivityTimeout,
    RateLimiter,
    clean,
    get_logger,
    post_with_activity,
    story_title_key,
)

logger = get_logger("editorial_client")

# Per-endpoint rate limiter cache for editorial (draft) API calls.
_EDITORIAL_RATE_LIMITERS: dict[str, RateLimiter] = {}


def reset_rate_limiters() -> None:
    """Reset all per-endpoint rate limiters (for testing)."""
    _EDITORIAL_RATE_LIMITERS.clear()


def _get_rate_limiter(endpoint: str) -> RateLimiter:
    """Return (creating if needed) a per-endpoint rate limiter."""
    limiter = _EDITORIAL_RATE_LIMITERS.get(endpoint)
    if limiter is None:
        cfg = RATE_LIMITS.get(endpoint, {"max_rpm": 10, "min_interval": 6.0})
        limiter = RateLimiter(
            max_rpm=int(cfg["max_rpm"]),
            min_interval=float(cfg["min_interval"]),
        )
        _EDITORIAL_RATE_LIMITERS[endpoint] = limiter
    return limiter


def _strip_code_fences(content: str | None) -> str:
    """Remove Markdown code block fences (```json ... ```) from model output."""
    if content is None:
        return ""
    content = content.strip()
    if content.startswith("```"):
        lines = content.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        content = "\n".join(lines).strip()
    return content


def _send_draft_request(
    http_session: requests.Session,
    endpoint: str,
    key: str,
    request: dict,
    limiter: RateLimiter,
) -> tuple[requests.Response | None, str | None]:
    """Send a single draft request (no retry).

    Returns (response, error_message). If error_message is not None, the caller
    should return immediately.
    """
    limiter_wait = limiter.acquire()
    if limiter_wait > 0:
        sleep(limiter_wait)
    try:
        response = post_with_activity(
            http_session,
            endpoint,
            headers={"Authorization": f"Bearer {key}"},
            json=request,
            allow_redirects=False,
            max_total=EDITORIAL_PER_REQUEST_TOTAL_SECONDS,
            idle_timeout=EDITORIAL_IDLE_TIMEOUT_SECONDS,
            connect_timeout=EDITORIAL_CONNECT_TIMEOUT,
        )
    except ActivityTimeout:
        limiter.record(success=False)
        return None, "Request timed out"
    except (requests.Timeout, requests.ConnectionError):
        limiter.record(success=False)
        return None, "Request timed out"
    status_code = getattr(response, "status_code", 0)
    try:
        status_code = int(status_code)
    except (TypeError, ValueError):
        status_code = 0
    if status_code == 429:
        limiter.record(success=False)
        return None, "HTTP 429"
    if status_code >= 400:
        limiter.record(success=False)
        try:
            body = response.text[:200]
        except Exception:
            body = "<unreadable>"
        return None, f"HTTP {status_code}: {body}"
    limiter.record(success=True)
    return response, ""


def _parse_draft_response(
    response: requests.Response,
    request: dict,
    batch: dict[int, dict],
) -> tuple[dict[int, dict], str]:
    """Parse and validate a draft API response."""
    try:
        response.raise_for_status()
        reply = response.json()
    except Exception as error:
        return {}, f"Failed to read response: {type(error).__name__}"
    if reply.get("error"):
        error_code = reply["error"].get("code")
        detail = f" ({error_code})" if type(error_code) is int else ""
        return {}, f"API error{detail}"
    try:
        choice = reply["choices"][0]
        message = choice["message"]
        if "tool_choice" in request:
            function = message["tool_calls"][0]["function"]
            if function["name"] != request["tool_choice"]["function"]["name"]:
                raise ValueError("Unexpected draft function")
            content = function["arguments"]
        else:
            content = message["content"]
            content = _strip_code_fences(content)
        returned = json.loads(content)["items"]
    except (IndexError, KeyError, TypeError, ValueError, AttributeError, StopIteration) as error:
        if choice.get("finish_reason") == "length":
            return {}, "Output limit reached"
        logger.warning("Draft response parse failed: %s", type(error).__name__)
        return {}, f"Response parse error: {type(error).__name__}"
    drafts = {}
    for row in returned:
        if not isinstance(row, dict):
            continue
        index = row.get("id")
        if type(index) is not int or index not in batch or index in drafts:
            continue
        evidence = clean(row.get("evidence"))
        headline = story_title_key(row.get("headline"))
        paragraphs = row.get("paragraphs")
        if not isinstance(paragraphs, list):
            continue
        from gushi.services.editorial import clean_draft_copy

        paragraphs = [clean_draft_copy(clean(p), batch[index]["body"]) for p in paragraphs]
        paragraphs = [p for p in paragraphs if p]
        if (
            EVIDENCE_LEN_MIN <= len(evidence) <= EVIDENCE_LEN_MAX
            and HEADLINE_LEN_MIN <= len(headline) <= HEADLINE_LEN_MAX
            and PARAGRAPHS_MIN <= len(paragraphs) <= PARAGRAPHS_MAX
            and all(1 <= len(p) <= PARAGRAPH_LEN_MAX for p in paragraphs)
        ):
            drafts[index] = {
                "headline": headline,
                "paragraphs": paragraphs,
                "evidence": evidence,
            }
    if not drafts:
        return {}, "No drafts passed the format check"
    status = f"Drafted {len(drafts)} stories with source excerpts for review"
    if model := clean(reply.get("model")):
        status += f" · Model used {model}"
    return drafts, status


def drafts_from_chat(
    batch: dict[int, dict],
    endpoint: str,
    key: str,
    request: dict,
    *,
    provider: str,
    session: requests.Session | None = None,
) -> tuple[dict[int, dict], str]:
    """Send an editorial request to a single provider and parse the result."""
    limiter = _get_rate_limiter(endpoint)
    http_session = session or requests
    try:
        response, error = _send_draft_request(http_session, endpoint, key, request, limiter)
        if error:
            return {}, error
        if response is None:
            return {}, "Request timed out"
        return _parse_draft_response(response, request, batch)
    except requests.HTTPError as error:
        body = ""
        try:
            body = error.response.text[:300]
        except Exception:
            body = "<unreadable>"
        print(
            f"{provider} | editorial | failed | code={error.response.status_code} | body={body!r}"
        )
        return {}, f"HTTP {error.response.status_code}"
    except requests.Timeout:
        return {}, "Request timed out"
    except requests.RequestException:
        return {}, "Network request failed"
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, StopIteration):
        return {}, "The response did not contain parseable drafts"
