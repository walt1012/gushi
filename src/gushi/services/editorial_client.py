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
)
from gushi.infra.providers import rate_limit_for
from gushi.infra.providers.base import check_response_status
from gushi.infra.utils import (
    ActivityTimeout,
    RateLimiter,
    clean,
    post_with_activity,
    story_title_key,
)
from gushi.models.drafts import clean_draft_copy, supported_details

# Per-endpoint rate limiter cache for editorial (draft) API calls.
_EDITORIAL_RATE_LIMITERS: dict[str, RateLimiter] = {}


def reset_rate_limiters() -> None:
    """Reset all per-endpoint rate limiters (for testing)."""
    _EDITORIAL_RATE_LIMITERS.clear()


def _get_rate_limiter(endpoint: str) -> RateLimiter:
    """Return (creating if needed) a per-endpoint rate limiter."""
    limiter = _EDITORIAL_RATE_LIMITERS.get(endpoint)
    if limiter is None:
        cfg = rate_limit_for(endpoint)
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
    except requests.RequestException as error:
        limiter.record(success=False)
        return None, f"Request failed: {type(error).__name__}"
    should_continue, error = check_response_status(response, limiter.record)
    if not should_continue:
        return None, error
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
    choice = {}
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
        paragraphs = [clean_draft_copy(clean(p), batch[index]["body"]) for p in paragraphs]
        paragraphs = [p for p in paragraphs if p]
        if (
            EVIDENCE_LEN_MIN <= len(evidence) <= EVIDENCE_LEN_MAX
            and evidence in batch[index]["body"]
            and HEADLINE_LEN_MIN <= len(headline) <= HEADLINE_LEN_MAX
            and PARAGRAPHS_MIN <= len(paragraphs) <= PARAGRAPHS_MAX
            and all(1 <= len(p) <= PARAGRAPH_LEN_MAX for p in paragraphs)
            and supported_details(headline, paragraphs, batch[index])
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
    session: requests.Session | None = None,
) -> tuple[dict[int, dict], str]:
    """Send an editorial request to a single provider and parse the result."""
    limiter = _get_rate_limiter(endpoint)
    http_session = session or requests
    response, error = _send_draft_request(http_session, endpoint, key, request, limiter)
    if error:
        return {}, error
    if response is None:
        return {}, "Request timed out"
    return _parse_draft_response(response, request, batch)
