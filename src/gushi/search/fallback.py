"""Generic fallback wrapper for search providers.

Decouples fallback logic from any specific provider implementation.
"""

from collections.abc import Callable
from typing import Any


class FallbackSearch:
    """Wrap a primary search provider with an optional fallback.

    Queries go to the primary first. If the primary returns no results and
    is stopped (auth/quota failure), the fallback provider is tried. Callers
    can also opt into trying the fallback after an empty result.
    """

    def __init__(
        self,
        primary: Any,
        fallback: Any = None,
        *,
        fallback_on_empty: bool = False,
        accept_results: Callable[[list[dict[str, Any]]], bool] | None = None,
    ) -> None:
        self.primary = primary
        self.fallback = fallback
        self.fallback_on_empty = fallback_on_empty
        self.accept_results = accept_results
        # Delegate session to primary for potential connection reuse
        self.session = getattr(primary, "session", None)

    def query(self, channel: str, query: str) -> list[dict[str, Any]]:
        results = self.primary.query(channel, query)
        accepted = bool(results) and (
            self.accept_results is None or self.accept_results(results)
        )
        if accepted:
            return results
        # Empty results can advance a chain when explicitly enabled.
        if self.fallback is not None and (
            self.fallback_on_empty or getattr(self.primary, "stopped", False)
        ):
            return self.fallback.query(channel, query)
        return []

    def reports(self) -> list[tuple[str, str]]:
        reports = self.primary.reports()
        if self.fallback is not None:
            reports.extend(self.fallback.reports())
        return reports