"""Generic fallback wrapper for search providers.

Decouples fallback logic from any specific provider implementation.
"""

from typing import Any


class FallbackSearch:
    """Wrap a primary search provider with an optional fallback.

    Queries go to the primary first. If the primary returns no results and
    is stopped (auth/quota failure), the fallback provider is tried.
    """

    def __init__(self, primary: Any, fallback: Any = None) -> None:
        self.primary = primary
        self.fallback = fallback

    @property
    def stopped(self) -> bool:
        return getattr(self.primary, "stopped", False) and (
            self.fallback is None or getattr(self.fallback, "stopped", False)
        )

    def query(self, channel: str, query: str) -> list[dict[str, Any]]:
        results = self.primary.query(channel, query)
        if results:
            return results
        # Only fallback if primary is stopped (auth/quota failure), not just empty results
        if self.fallback is not None and getattr(self.primary, "stopped", False):
            return self.fallback.query(channel, query)
        return []
