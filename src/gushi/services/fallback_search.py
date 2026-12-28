"""Generic fallback wrapper for search providers.

Decouples fallback logic from any specific provider implementation.
"""

from __future__ import annotations

from typing import Any

from gushi.services.merged_search import MergedSearchService


class FallbackSearch:
    """Wrap a primary search provider with one or more fallbacks.

    Queries go to the primary first. If the primary returns no results and
    is stopped (auth/quota failure), fallbacks are tried in order. Callers
    can also opt into trying fallbacks after an empty result.

    When ``use_merged`` is True, callers replay empty/failed queries through
    ``fallback_queries()`` so all of them are submitted in one merged LLM
    request instead of one request per query.

    Parameters
    ----------
    primary:
        The first search provider to try.
    *fallbacks:
        Additional providers tried when the primary is exhausted.
    fallback_on_empty:
        If True, allow fallback when the primary returns an empty result.
    merged_search_prompt:
        Business prompt for merged search.  Required when any fallback
        supports merged search (Kilo, OpenRouter).
    use_merged:
        Group fallback queries into one merged search request.
    """

    def __init__(
        self,
        primary: Any | None,
        *fallbacks: Any,
        fallback_on_empty: bool = False,
        merged_search_prompt: str | None = None,
        use_merged: bool = True,
    ) -> None:
        self.primary = primary
        self.fallbacks = list(fallbacks)
        self.fallback_on_empty = fallback_on_empty
        self.merged_search_prompt = merged_search_prompt
        self.use_merged = use_merged
        # Delegate session to primary for potential connection reuse
        self.session = getattr(primary, "session", None)

    def _should_fallback(self) -> bool:
        stopped = getattr(self.primary, "stopped", False) if self.primary is not None else True
        return bool(self.fallbacks) and (self.fallback_on_empty or stopped)

    def query(
        self, channel: str, query: str, system_prompt: str | None = None
    ) -> list[dict[str, Any]]:
        results = (
            self.primary.query(channel, query, system_prompt=system_prompt)
            if self.primary is not None
            else []
        )
        if results:
            return results
        if not self._should_fallback():
            return []
        if self.use_merged:
            return []
        for fallback in self.fallbacks:
            if fallback is None:
                continue
            more = fallback.query(channel, query, system_prompt=system_prompt)
            if more:
                return more
        return []

    def fallback_queries(self, queries: list[tuple[str, str]]) -> list[dict[str, Any]]:
        """Send an explicit query set to fallbacks, bypassing the primary."""
        if not self.fallbacks:
            return []
        if self.use_merged:
            return self._run_merged(queries)
        results: list[dict[str, Any]] = []
        for channel, query in queries:
            for fallback in self.fallbacks:
                if fallback is None:
                    continue
                more = fallback.query(channel, query)
                if more:
                    results.extend(more)
                    break
        return results

    def _run_merged(self, queries: list[tuple[str, str]]) -> list[dict[str, Any]]:
        for fallback in self.fallbacks:
            if fallback is None:
                continue
            service = MergedSearchService(fallback, self.merged_search_prompt or "")
            results = service.query_merged(queries)
            if results:
                return results
        return []
