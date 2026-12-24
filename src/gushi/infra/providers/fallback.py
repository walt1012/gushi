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

    When ``fallback_on_empty`` is True, failed queries are buffered instead
    of being sent to the fallback one-by-one.  Call ``flush_merged()`` after
    the query loop to submit all buffered queries to fallbacks that support
    merged search (Kilo, OpenRouter), saving free-tier API quota.

    Parameters
    ----------
    primary:
        The first search provider to try.
    *fallbacks:
        Additional providers tried when the primary is exhausted.
    fallback_on_empty:
        If True, buffer empty results from the primary for merged-search
        retry instead of returning immediately.
    merged_search_prompt:
        Business prompt for merged search.  Required when any fallback
        supports merged search (Kilo, OpenRouter).
    """

    def __init__(
        self,
        primary: Any,
        *fallbacks: Any,
        fallback_on_empty: bool = False,
        merged_search_prompt: str | None = None,
    ) -> None:
        self.primary = primary
        self.fallbacks = list(fallbacks)
        self.fallback_on_empty = fallback_on_empty
        self.merged_search_prompt = merged_search_prompt
        # Delegate session to primary for potential connection reuse
        self.session = getattr(primary, "session", None)
        # Buffered (channel, query) pairs that the primary returned empty for.
        self._pending_queries: list[tuple[str, str]] = []

    def query(
        self, channel: str, query: str, system_prompt: str | None = None
    ) -> list[dict[str, Any]]:
        results = self.primary.query(channel, query, system_prompt=system_prompt)
        if results:
            return results
        # Empty results: buffer for later batch flush via flush_merged().
        if self.fallbacks and (self.fallback_on_empty or getattr(self.primary, "stopped", False)):
            self._pending_queries.append((channel, query))
        return []

    def flush_merged(self) -> list[dict[str, Any]]:
        """Submit all buffered failed queries to fallbacks via merged search.

        Wraps each fallback in a ``MergedSearchService`` and submits all
        buffered queries in a single batched LLM call.  Stops at the first
        fallback that returns results.
        """
        if not self._pending_queries:
            return []

        pending = self._pending_queries
        self._pending_queries = []

        for fallback in self.fallbacks:
            if fallback is None:
                continue
            service = MergedSearchService(fallback, self.merged_search_prompt or "")
            results = service.query_merged(pending)
            if results:
                return results

        self._log_all_failed(pending)
        return []

    def reports(self) -> list[tuple[str, str]]:
        reports = self.primary.reports()
        for fallback in self.fallbacks:
            if fallback is not None:
                reports.extend(fallback.reports())
        return reports

    def _log_all_failed(self, pending: list[tuple[str, str]]) -> None:
        """Log when all fallbacks fail for merged search."""
        import logging

        logger = logging.getLogger("gushi.fallback")
        logger.warning(
            "fallback | merged | all_failed | pending_queries=%d | fallbacks=%d",
            len(pending),
            len(self.fallbacks),
        )
