"""Tests for the provider registry and factory."""

import unittest
from unittest.mock import Mock, patch

import requests

from gushi.infra.providers import (
    CloudflareProvider,
    OpenAICompatProvider,
    QianfanProvider,
    create_provider,
    find_provider,
)
from gushi.infra.providers.errors import should_fallback
from gushi.infra.providers.registry import require_provider
from gushi.infra.providers.routing import route_specs, validate_routes
from gushi.services.search_query import query_provider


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
            ("openrouter", OpenAICompatProvider, "or-key"),
            ("kilo", OpenAICompatProvider, "kilo-key"),
            ("groq", OpenAICompatProvider, "groq-key"),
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


class ProviderCapabilityTests(unittest.TestCase):
    def test_editorial_capabilities_come_from_registry(self):
        self.assertTrue(require_provider("gemini").supports_response_format)
        self.assertFalse(require_provider("kilo").supports_response_format)
        self.assertTrue(require_provider("openrouter").supports_provider_param)
        self.assertFalse(require_provider("gemini").supports_provider_param)


class ProviderRoutingTests(unittest.TestCase):
    def test_stage_routes_preserve_order(self):
        self.assertEqual(
            [spec.id for spec in route_specs("editorial")],
            ["gemini", "openrouter", "kilo"],
        )
        self.assertEqual(
            [spec.id for spec in route_specs("normalize")],
            ["openrouter", "kilo"],
        )

    def test_route_override_skips_unknown_provider(self):
        specs = route_specs("editorial", ["Kilo", "missing", "Google AI Studio"])
        self.assertEqual([spec.id for spec in specs], ["kilo", "gemini"])

    def test_configured_routes_are_valid(self):
        validate_routes()


class ProviderErrorTests(unittest.TestCase):
    def test_falls_back_on_retryable_error_kinds(self):
        provider = Mock(stopped=False, error_kind="timeout")
        self.assertTrue(should_fallback(provider))

    def test_does_not_fall_back_on_invalid_request(self):
        provider = Mock(stopped=False, error_kind="invalid_request")
        self.assertFalse(should_fallback(provider))

    @patch("gushi.infra.providers.base.post_with_timeout")
    def test_rate_limit_sets_error_kind(self, post):
        response = Mock(status_code=429, headers={"Retry-After": "5"})
        post.return_value = response
        provider = OpenAICompatProvider("key", require_provider("groq"))
        self.addCleanup(provider.session.close)
        provider.MAX_RETRIES = 0

        self.assertEqual(query_provider(provider, "web", "固始"), [])
        self.assertEqual(provider.error_kind, "rate_limit")
        self.assertTrue(provider.stopped)

    @patch("gushi.infra.providers.base.post_with_timeout")
    def test_server_error_sets_error_kind(self, post):
        response = Mock(status_code=500, headers={})
        response.raise_for_status.side_effect = requests.HTTPError(response=response)
        post.return_value = response
        provider = OpenAICompatProvider("key", require_provider("groq"))
        self.addCleanup(provider.session.close)
        provider.MAX_RETRIES = 0

        query_provider(provider, "web", "固始")
        self.assertEqual(provider.error_kind, "server")


if __name__ == "__main__":
    unittest.main()
