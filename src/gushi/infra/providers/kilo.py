"""Kilo provider."""

from gushi.infra.providers.base import BaseProvider
from gushi.infra.providers.registry import KILO_ENDPOINT, KILO_MODEL


class KiloProvider(BaseProvider):
    """Kilo provider."""

    ENDPOINT = KILO_ENDPOINT
    MODEL = KILO_MODEL
    PROVIDER_NAME = "Kilo"


__all__ = ["KiloProvider", "KILO_ENDPOINT", "KILO_MODEL"]
