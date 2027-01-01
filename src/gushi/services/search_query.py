"""Run a provider query and parse its output into domain results."""

from __future__ import annotations

from typing import Any

from gushi.infra.providers.base import BaseProvider
from gushi.services.search_parsing import parse_results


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
