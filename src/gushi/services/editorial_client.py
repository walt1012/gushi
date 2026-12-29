"""Editorial draft API client (HTTP, rate limiting, response parsing)."""

from __future__ import annotations

import json
from time import sleep

import requests

from gushi.infra.config import (
    CONNECT_TIMEOUT,
    EDITORIAL_PER_REQUEST_TOTAL_SECONDS,
    EVIDENCE_LEN_MAX,
    EVIDENCE_LEN_MIN,
    HEADLINE_LEN_MAX,
    HEADLINE_LEN_MIN,
    PARAGRAPH_LEN_MAX,
    PARAGRAPH_LEN_MIN,
    PARAGRAPHS_MAX,
    PARAGRAPHS_MIN,
    STORY_LEN_MIN,
)
from gushi.infra.providers.base import check_response_status
from gushi.infra.utils import (
    RateLimiter,
    RequestTimeout,
    clean,
    post_with_timeout,
    story_title_key,
    strip_code_fences,
)
from gushi.infra.utils.ratelimit import reset_shared_rate_limiters, shared_rate_limiter
from gushi.models.drafts import clean_draft_copy, supported_details


def reset_rate_limiters() -> None:
    """Reset all per-endpoint rate limiters (for testing)."""
    reset_shared_rate_limiters()


def _get_rate_limiter(endpoint: str) -> RateLimiter:
    """Return the process-wide rate limiter for an endpoint."""
    return shared_rate_limiter(endpoint)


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
        response = post_with_timeout(
            http_session,
            endpoint,
            headers={"Authorization": f"Bearer {key}"},
            json=request,
            allow_redirects=False,
            max_total=EDITORIAL_PER_REQUEST_TOTAL_SECONDS,
            connect_timeout=CONNECT_TIMEOUT,
        )
    except RequestTimeout:
        limiter.record(success=False)
        return None, "Request timed out"
    except requests.RequestException as error:
        limiter.record(success=False)
        return None, f"Request failed: {type(error).__name__}"
    should_continue, error = check_response_status(response, limiter.record)
    if not should_continue:
        detail = error or "HTTP error"
        body = (getattr(response, "text", "") or "").strip()
        if body and getattr(response, "status_code", 0) != 429:
            detail += f" ({body[:200]})"
        return None, detail
    return response, ""


def _parse_draft_response(
    response: requests.Response,
    batch: dict[int, dict],
) -> tuple[dict[int, dict], str]:
    """Parse and validate a draft API response."""
    try:
        response.raise_for_status()
        reply = response.json()
    except Exception as error:
        return {}, f"Failed to read response: {type(error).__name__}"
    if not isinstance(reply, dict):
        return {}, "Response parse error: TypeError"
    if reply.get("error"):
        error_value = reply["error"]
        error_code = error_value.get("code") if isinstance(error_value, dict) else None
        detail = f" ({error_code})" if type(error_code) is int else ""
        return {}, f"API error{detail}"
    choice = {}
    try:
        choice = reply["choices"][0]
        message = choice["message"]
        content = strip_code_fences(message["content"])
        returned = json.loads(content)["items"]
    except (IndexError, KeyError, TypeError, ValueError, AttributeError) as error:
        if choice.get("finish_reason") == "length":
            return {}, "Output limit reached"
        return {}, f"Response parse error: {type(error).__name__}"
    if not isinstance(returned, list):
        return {}, "Response parse error: TypeError"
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
            and all(PARAGRAPH_LEN_MIN <= len(p) <= PARAGRAPH_LEN_MAX for p in paragraphs)
            and sum(len(p) for p in paragraphs) >= STORY_LEN_MIN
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
    return _parse_draft_response(response, batch)
