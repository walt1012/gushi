"""Tests for the provider registry and factory."""

import unittest
from unittest.mock import patch

from gushi.infra.providers import (
    CloudflareProvider,
    GroqProvider,
    KiloProvider,
    OpenRouterProvider,
    QianfanProvider,
    create_provider,
    find_provider,
)


class ProviderRegistryTests(unittest.TestCase):
    def test_lookup_accepts_id_or_display_name(self):
        self.assertEqual(find_provider("gemini").name, "Google AI Studio")
        self.assertEqual(find_provider("Google AI Studio").id, "gemini")
        self.assertIsNone(find_provider("missing"))

    @patch.dict(
        "os.environ",
        {
            "OPENROUTER_API_KEY": "or-key",
            "KILO_API_KEY": "kilo-key",
            "GROQ_API_KEY": "groq-key",
            "QIANFAN_API_KEY": "qianfan-key",
            "CLOUDFLARE_API_KEY": "cf-key",
            "CLOUDFLARE_ACCOUNT_ID": "account",
        },
    )
    def test_factory_builds_provider_classes_from_registry(self):
        cases = (
            ("openrouter", OpenRouterProvider, "or-key"),
            ("kilo", KiloProvider, "kilo-key"),
            ("groq", GroqProvider, "groq-key"),
            ("qianfan", QianfanProvider, "qianfan-key"),
            ("cloudflare", CloudflareProvider, "cf-key"),
        )
        for identifier, expected, key in cases:
            provider = create_provider(identifier)
            self.addCleanup(provider.session.close)
            self.assertIsInstance(provider, expected)
            self.assertEqual(provider.key, key)

    @patch.dict("os.environ", {"CLOUDFLARE_API_KEY": "cf-key", "CLOUDFLARE_ACCOUNT_ID": "acct"})
    def test_cloudflare_factory_passes_account_id(self):
        provider = create_provider("cloudflare")
        self.addCleanup(provider.session.close)
        self.assertEqual(provider.account_id, "acct")
        self.assertIn("/accounts/acct/", provider._endpoint())


if __name__ == "__main__":
    unittest.main()
