"""Generic fallback wrapper for search providers.

Decouples fallback logic from any specific provider implementation.
"""

from typing import Any


class FallbackSearch:
    """Wrap a primary search provider with one or more fallbacks.

    Queries go to the primary first. If the primary returns no results and
    is stopped (auth/quota failure), fallbacks are tried in order. Callers
    can also opt into trying fallbacks after an empty result.

    When ``fallback_on_empty`` is True, failed queries are buffered instead
    of being sent to the fallback one-by-one.  Call ``flush_merged()`` after
    the query loop to submit all buffered queries to fallbacks that support
    ``query_merged`` (Kilo and OpenRouter do), saving free-tier API quota.
    """

    def __init__(
        self,
        primary: Any,
        *fallbacks: Any,
        fallback_on_empty: bool = False,
    ) -> None:
        self.primary = primary
        self.fallbacks = list(fallbacks)
        self.fallback_on_empty = fallback_on_empty
        # Delegate session to primary for potential connection reuse
        self.session = getattr(primary, "session", None)
        # Buffered (channel, query) pairs that the primary returned empty for.
        self._pending_queries: list[tuple[str, str]] = []

    def query(self, channel: str, query: str) -> list[dict[str, Any]]:
        results = self.primary.query(channel, query)
        if results:
            return results
        # Empty results: try fallbacks immediately (not buffered) so no query
        # is lost if flush_merged() is never called or all fallbacks fail.
        if self.fallbacks and (
            self.fallback_on_empty or getattr(self.primary, "stopped", False)
        ):
            for fallback in self.fallbacks:
                if fallback is None:
                    continue
                if hasattr(fallback, "query_merged"):
                    results = fallback.query_merged([(channel, query)])
                else:
                    results = fallback.query(channel, query)
                if results:
                    return results
            # All fallbacks failed too - buffer for potential batch flush later.
            self._pending_queries.append((channel, query))
        return []

    def flush_merged(self) -> list[dict[str, Any]]:
        """Submit all buffered failed queries to fallbacks in order.

        Tries each fallback that supports ``query_merged`` (Kilo, OpenRouter)
        with a single batched LLM request.  Falls back to individual
        ``fallback.query`` calls for providers without ``query_merged``.
        Stops at the first fallback that returns results.

        Returns
        -------
        list of search-result dicts from the first successful fallback.
        """
        if not self._pending_queries:
            return []

        pending = self._pending_queries
        self._pending_queries = []

        for fallback in self.fallbacks:
            if fallback is None:
                continue
            if hasattr(fallback, "query_merged"):
                results = fallback.query_merged(pending)
                if results:
                    return results
            else:
                all_results: list[dict[str, Any]] = []
                for channel, query in pending:
                    all_results.extend(fallback.query(channel, query))
                if all_results:
                    return all_results

        return []

    def reports(self) -> list[tuple[str, str]]:
        reports = self.primary.reports()
        for fallback in self.fallbacks:
            if fallback is not None:
                reports.extend(fallback.reports())
        return reports