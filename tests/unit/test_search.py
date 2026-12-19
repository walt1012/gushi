"""Tests for LLM-backed search prompt routing and fallback behavior."""

import unittest
from unittest.mock import Mock

from gushi.search import FallbackSearch, GroqSearch


class SearchFlowTests(unittest.TestCase):
    def test_groq_history_prompt_requests_events_not_news_search_results(self):
        def system_prompt(channel):
            provider = GroqSearch("test-key")
            self.addCleanup(provider.session.close)
            response = Mock()
            response.status_code = 200
            response.json.return_value = {"choices": [{"message": {"content": "[]"}}]}
            provider.session.post = Mock(return_value=response)

            provider.query(channel, "12月16日 历史上的今天")
            payload = provider.session.post.call_args.kwargs["json"]
            return payload["messages"][0]["content"]

        history_prompt = system_prompt("history")
        news_prompt = system_prompt("web")

        self.assertIn("重大历史事件", history_prompt)
        self.assertNotIn("固始县", history_prompt)
        self.assertNotIn("来源", history_prompt)
        self.assertNotIn("网址", history_prompt)
        self.assertIn("固始县相关", news_prompt)

    def test_groq_parses_batch_of_events_without_urls(self):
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
        provider.session.post = Mock(return_value=response)

        results = provider.query("history", "12月16日 历史上的今天")

        self.assertEqual(
            provider.session.post.call_args.kwargs["json"]["max_tokens"],
            768,
        )
        self.assertEqual(
            results,
            [
                {"year": 1978, "event": "中美两国政府发表建交公报"},
                {"year": 2001, "event": "中国正式加入世界贸易组织"},
            ],
        )

    def test_history_fallback_tries_kilo_after_empty_results(self):
        qianfan = Mock()
        qianfan.query.return_value = []
        qianfan.stopped = False
        groq = Mock()
        groq.query.return_value = []
        groq.stopped = False
        kilo = Mock()
        expected = {
            "url": "https://example.org/history",
            "title": "History",
            "text": "历史事件",
        }
        kilo.query.return_value = [expected]
        history = FallbackSearch(
            FallbackSearch(qianfan, groq, fallback_on_empty=True),
            kilo,
            fallback_on_empty=True,
        )

        self.assertEqual(history.query("history", "历史上的今天"), [expected])
        qianfan.query.assert_called_once()
        groq.query.assert_called_once()
        kilo.query.assert_called_once()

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
