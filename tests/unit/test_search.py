"""Tests for LLM-backed search prompt routing and fallback behavior."""

import unittest
from unittest.mock import Mock, patch

from gushi.infra.providers import FallbackSearch, GroqSearch


class SearchFlowTests(unittest.TestCase):
    @patch("gushi.infra.providers.base.post_with_activity")
    def test_groq_history_prompt_requests_events_not_news_search_results(self, post):
        response = Mock(status_code=200)
        response.json.return_value = {"choices": [{"message": {"content": "[]"}}]}
        post.return_value = response

        def system_prompt(channel):
            provider = GroqSearch("test-key")
            self.addCleanup(provider.session.close)

            provider.query(channel, "12月16日 历史上的今天")
            payload = post.call_args.kwargs["json"]
            return payload["messages"][0]["content"]

        history_prompt = system_prompt("history")
        news_prompt = system_prompt("web")

        self.assertIn("重大历史事件", history_prompt)
        self.assertNotIn("固始县", history_prompt)
        self.assertNotIn("来源", history_prompt)
        self.assertNotIn("网址", history_prompt)
        self.assertIn("固始县相关", news_prompt)

    @patch("gushi.infra.providers.base.post_with_activity")
    def test_groq_parses_batch_of_events_without_urls(self, post):
        provider = GroqSearch("test-key")
        self.addCleanup(provider.session.close)
        response = Mock()
        response.status_code = 200
        response.json.return_value = {
            "choices": [
                {
                    "message": {
                        "content": (
                            '[{"year":1978,"event":"中美两国政府发表建交公报"},'
                            '{"year":2001,"event":"中国正式加入世界贸易组织"}]'
                        )
                    }
                }
            ]
        }
        post.return_value = response

        results = provider.query("history", "12月16日 历史上的今天")

        self.assertEqual(
            post.call_args.kwargs["json"]["max_tokens"],
            768,
        )
        self.assertEqual(
            results,
            [
                {"year": 1978, "event": "中美两国政府发表建交公报"},
                {"year": 2001, "event": "中国正式加入世界贸易组织"},
            ],
        )

    @patch("gushi.infra.providers.fallback.MergedSearchService")
    def test_history_fallback_tries_kilo_after_empty_results(self, mock_service_cls):
        groq = Mock()
        groq.query.return_value = []
        groq.stopped = False
        kilo = Mock()
        expected = {
            "year": 1978,
            "event": "中美两国政府发表建交公报",
        }
        mock_service = Mock()
        mock_service.query_merged.return_value = [expected]
        mock_service_cls.return_value = mock_service
        history = FallbackSearch(groq, kilo, fallback_on_empty=True, merged_search_prompt="test prompt")

        self.assertEqual(history.query("history", "历史上的今天"), [])
        self.assertEqual(history.flush_merged(), [expected])
        groq.query.assert_called_once()
        mock_service.query_merged.assert_called_once()

    def test_default_fallback_still_waits_for_stopped_primary(self):
        primary = Mock()
        primary.query.return_value = []
        primary.stopped = False
        fallback = Mock()
        search = FallbackSearch(primary, fallback)

        self.assertEqual(search.query("web", "固始县"), [])
        fallback.query.assert_not_called()


if __name__ == "__main__":
    unittest.main()
