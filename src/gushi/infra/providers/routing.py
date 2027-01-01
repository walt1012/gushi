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


def validate_routes() -> None:
    """Validate stage routes reference known, non-duplicated providers."""
    errors: list[str] = []
    for stage, identifiers in ROUTES.items():
        if not identifiers:
            errors.append(f"route {stage!r} is empty")
            continue
        seen: set[str] = set()
        for identifier in identifiers:
            try:
                spec = require_provider(identifier)
            except KeyError:
                errors.append(f"route {stage!r} references unknown provider {identifier!r}")
                continue
            if spec.id in seen:
                errors.append(f"route {stage!r} repeats provider {spec.id!r}")
            seen.add(spec.id)
    if errors:
        raise ValueError("Invalid provider routes: " + "; ".join(errors))


__all__ = ["ROUTES", "create_route", "route_specs", "validate_routes"]
