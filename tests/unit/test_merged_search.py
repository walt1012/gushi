"""Tests for merged search retry and date handling."""

import json
import re
import unittest
from unittest.mock import Mock, patch

from gushi.services.merged_search import MERGED_SEARCH_PROMPT, MergedSearchService


class FakeProvider:
    PROVIDER_NAME = "Fake"
    ENDPOINT = "https://example.org/search"
    MAX_RETRIES = 1

    def __init__(self):
        self.key = "key"
        self.session = Mock()
        self.stopped = False
        self.failures = 0
        self.last_error = ""
        self.stats = {}

    def _current_model(self):
        return "model"

    def _parse_response(self, response):
        return response.text

    def _rate_limiter_acquire(self):
        return None

    def _rate_limiter_record(self, success, retry_after=None):
        return None


def response(status, text="", headers=None):
    result = Mock()
    result.status_code = status
    result.text = text
    result.headers = headers or {}
    result.json.return_value = {}
    return result


class MergedSearchTests(unittest.TestCase):
    def test_prompt_requires_published_on(self):
        self.assertIn("published_on", MERGED_SEARCH_PROMPT)

    def test_missing_published_on_is_filled(self):
        provider = FakeProvider()
        service = MergedSearchService(provider, MERGED_SEARCH_PROMPT)
        content = json.dumps(
            [
                {
                    "url": "https://example.org/a",
                    "title": "固始新闻",
                    "snippet": "内容",
                    "category": "",
                }
            ]
        )
        results = service._parse_merged_results(content, [("web", "固始")])
        self.assertEqual(len(results), 1)
        self.assertRegex(results[0]["published_on"], re.compile(r"^\d{4}-\d{2}-\d{2}$"))

    @patch("gushi.services.merged_search.post_with_activity")
    def test_retries_after_429_then_succeeds(self, post):
        provider = FakeProvider()
        content = json.dumps(
            [
                {
                    "url": "https://example.org/a",
                    "title": "固始新闻",
                    "snippet": "内容",
                    "published_on": "2026-12-25",
                    "category": "",
                }
            ]
        )
        post.side_effect = [response(429), response(200, text=content)]
        service = MergedSearchService(provider, MERGED_SEARCH_PROMPT)

        results = service.query_merged([("web", "固始")])

        self.assertEqual(len(results), 1)
        self.assertEqual(post.call_count, 2)
        self.assertFalse(provider.stopped)


if __name__ == "__main__":
    unittest.main()
