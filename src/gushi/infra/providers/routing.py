"""Stage-level provider routes, adapted from nanobot's provider routing."""

from __future__ import annotations

from gushi.infra.providers.base import BaseProvider
from gushi.infra.providers.factory import create_provider
from gushi.infra.providers.registry import ProviderSpec, require_provider

ROUTES: dict[str, tuple[str, ...]] = {
    "news": ("qianfan", "openrouter", "kilo"),
    "history": ("groq", "cloudflare"),
    "normalize": ("openrouter", "kilo"),
    "editorial": ("gemini", "openrouter", "kilo"),
}


def route_specs(stage: str, identifiers: list[str] | None = None) -> list[ProviderSpec]:
    """Return specs for a stage route, optionally overridden by names or ids."""
    selected = identifiers if identifiers is not None else ROUTES[stage]
    if identifiers is not None:
        specs = []
        for identifier in selected:
            try:
                specs.append(require_provider(identifier))
            except KeyError:
                continue
        return specs
    return [require_provider(identifier) for identifier in selected]


def create_route(
    stage: str,
    *,
    max_total: float = 120.0,
    identifiers: list[str] | None = None,
) -> list[BaseProvider]:
    """Instantiate every provider in a stage route, in order."""
    return [create_provider(spec, max_total=max_total) for spec in route_specs(stage, identifiers)]


__all__ = ["ROUTES", "create_route", "route_specs"]
