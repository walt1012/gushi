"""Run provider queries and parse their output into domain leads and events."""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlsplit

from gushi.infra.providers.base import BaseProvider
from gushi.infra.utils import clean, public_url, strip_code_fences
from gushi.infra.utils.model_json import load_model_json
from gushi.models.leads import Lead


def parse_history_results(content: str | dict | Any) -> list[dict[str, Any]]:
    try:
        if isinstance(content, dict):
            parsed = content
        elif isinstance(content, str):
            parsed = load_model_json(content)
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


def parse_search_results(
    content: str,
    finish_reason: str = "",
) -> tuple[list[Lead], str, str]:
    """Return ``(results, error, error_kind)`` for a model search response."""
    if not isinstance(content, str):
        return (
            [],
            f"model returned non-text content (finish_reason={finish_reason or 'unknown'})",
            "empty",
        )

    text = strip_code_fences(content)

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as error:
        match = re.search(r"[\[{].*[\]}]", text, re.DOTALL)
        context = f"finish_reason={finish_reason or 'unknown'}, chars={len(text)}, {error}"
        if not match:
            return [], f"invalid model JSON ({context}): {text[:120]!r}", "parse"
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError:
            return [], f"invalid model JSON ({context}): {text[:120]!r}", "parse"

    if isinstance(parsed, list):
        items = parsed
    elif isinstance(parsed, dict):
        items = parsed.get("results", parsed.get("items", []))
    else:
        items = []

    results: list[Lead] = []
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
    return results, "", ""


def parse_results(
    content: Any,
    channel: str = "web",
    *,
    finish_reason: str = "",
) -> tuple[list[Lead], str, str]:
    """Dispatch parsing for the queried channel."""
    if channel == "history":
        return parse_history_results(content), "", ""
    return parse_search_results(content, finish_reason)


def query_provider(
    provider: BaseProvider,
    channel: str,
    query: str,
    system_prompt: str | None = None,
    *,
    max_total: float | None = None,
) -> list[dict[str, Any]]:
    """Send a query through a provider and parse its results in the service layer."""
    payload = provider.build_query_payload(channel, query, system_prompt)
    parser = getattr(provider, "parse_query_response", None)
    if parser is not None:
        return provider.post_query(channel, payload, parser, max_total=max_total)

    def parse_success(response, channel: str, stats: dict) -> list[dict[str, Any]]:
        content = provider._parse_response(response)
        results, error, error_kind = parse_results(
            content, channel, finish_reason=provider.last_finish_reason
        )
        if results:
            provider.last_error = ""
            provider.error_kind = ""
        elif error:
            provider.last_error = error
            provider.error_kind = error_kind or "parse"
        elif not provider.last_error:
            provider.error_kind = "empty"
            provider.last_error = (
                f"model returned no usable results (length={len(content or '')}, "
                f"finish_reason={provider.last_finish_reason or 'unknown'})"
            )
        stats["hits"] += len(results)
        provider.failures = 0
        provider._rate_limiter_record(success=True)
        return results

    return provider.post_query(channel, payload, parse_success, max_total=max_total)


__all__ = [
    "parse_history_results",
    "parse_results",
    "parse_search_results",
    "query_provider",
]
