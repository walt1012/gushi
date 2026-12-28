"""Kilo provider."""

from gushi.infra.providers.base import BaseProvider

KILO_ENDPOINT = "https://ai-gateway.kilo.ai/api/v1/chat/completions"
KILO_MODEL = "kilo-auto/free"


class KiloProvider(BaseProvider):
    """Kilo provider."""

    ENDPOINT = KILO_ENDPOINT
    MODEL = KILO_MODEL
    PROVIDER_NAME = "Kilo"


__all__ = ["KiloProvider", "KILO_ENDPOINT", "KILO_MODEL"]
