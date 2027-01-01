"""Tests for LLM-backed search prompt routing and fallback behavior."""

import unittest
from datetime import date
from unittest.mock import Mock, patch

from gushi.infra.providers import CloudflareProvider, OpenAICompatProvider
from gushi.infra.providers.registry import require_provider
from gushi.services.fallback_search import FallbackSearch
from gushi.services.news_discovery import find_news, news_queries
from gushi.services.search_parsing import parse_history_results, parse_search_results
from gushi.services.search_query import query_provider

ROW = {
    "url": "https://example.org/news/1",
    "host": "example.org",
    "source": "Example",
    "title": "固始县举行线上招聘会",
    "text": "固始县总工会举行线上招聘会，54家企业提供1365个岗位，活动持续三天。",
    "published_on": "2026-12-16",
}


class _FakeSearch:
    def __init__(self, results, merged=()):
        self.results = list(results)
        self.merged = list(merged)
        self.queries = []
        self.merged_calls = 0

    def query(self, channel, query, system_prompt=None):
        self.queries.append((channel, query))
        return list(self.results)

    def fallback_queries(self, queries):
        self.merged_calls += 1
        return list(self.merged)


class SearchTests(unittest.TestCase):
    @patch("gushi.infra.providers.base.post_with_timeout")
    def test_groq_parses_batch_of_events_without_urls(self, post):
        provider = OpenAICompatProvider("test-key", require_provider("groq"))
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

        results = query_provider(provider, "history", "12月16日 历史上的今天")

        self.assertEqual(
            results,
            [
                {"year": 1978, "event": "中美两国政府发表建交公报"},
                {"year": 2001, "event": "中国正式加入世界贸易组织"},
            ],
        )

    @patch("gushi.services.fallback_search.MergedSearchService")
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
        history = FallbackSearch(groq, kilo, merged_search_prompt="test prompt")

        self.assertEqual(history.fallback_queries([("history", "历史上的今天")]), [expected])
        mock_service.query_merged.assert_called_once_with([("history", "历史上的今天")])

    def test_default_fallback_still_waits_for_stopped_primary(self):
        primary = Mock()
        primary.query.return_value = []
        primary.stopped = False
        fallback = Mock()
        search = FallbackSearch(primary, fallback)

        self.assertEqual(search.query("web", "固始县"), [])
        fallback.query.assert_not_called()

    def test_parse_results_accepts_markdown_fenced_array(self):
        content = '```json\n[{"url": "https://example.org/news", "title": "固始新闻", "text": "正文"}]\n```'
        results, error, error_kind = parse_search_results(content)

        self.assertEqual(error, "")
        self.assertEqual(error_kind, "")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["url"], "https://example.org/news")

    def test_direct_history_fallback_uses_fallback_provider(self):
        primary = Mock()
        primary.query.return_value = []
        primary.stopped = False
        fallback = Mock()
        fallback.query.return_value = [{"year": 1978, "event": "中美两国政府发表建交公报"}]
        search = FallbackSearch(primary, fallback, fallback_on_empty=True, use_merged=False)

        results = search.query("history", "12月16日", system_prompt="prompt")

        self.assertEqual(results, [{"year": 1978, "event": "中美两国政府发表建交公报"}])
        primary.query.assert_called_once()
        fallback.query.assert_called_once_with("history", "12月16日", system_prompt="prompt")

    @patch("gushi.services.fallback_search.MergedSearchService")
    def test_fallback_after_primary_stops_following_earlier_results(self, mock_service_cls):
        primary = Mock()
        primary.query.side_effect = [[{"url": "https://example.org/1"}], []]
        primary.stopped = False
        fallback = Mock()
        expected = [{"url": "https://example.org/2"}]
        mock_service = Mock()
        mock_service.query_merged.return_value = expected
        mock_service_cls.return_value = mock_service
        search = FallbackSearch(primary, fallback, merged_search_prompt="prompt")

        first = search.query("web", "固始")
        self.assertEqual(first, [{"url": "https://example.org/1"}])
        primary.stopped = True
        self.assertEqual(search.query("web", "固始 2"), [])
        self.assertEqual(search.fallback_queries([("web", "固始 2")]), expected)
        mock_service.query_merged.assert_called_once_with([("web", "固始 2")])

    def test_stopped_primary_uses_direct_fallbacks_in_order(self):
        primary = Mock()
        primary.query.return_value = []
        primary.stopped = True
        first = Mock()
        first.query.return_value = []
        second = Mock()
        second.query.return_value = [{"year": 1978, "event": "x"}]
        search = FallbackSearch(primary, first, second, use_merged=False)

        results = search.query("history", "12月16日")

        self.assertEqual(results, [{"year": 1978, "event": "x"}])
        first.query.assert_called_once()
        second.query.assert_called_once()

    @patch("gushi.infra.providers.base.post_with_timeout")
    def test_null_response_content_does_not_crash(self, post):
        provider = OpenAICompatProvider("test-key", require_provider("groq"))
        self.addCleanup(provider.session.close)
        response = Mock()
        response.status_code = 200
        response.json.return_value = {"choices": [{"message": {"content": None}}]}
        response.iter_content.return_value = []
        post.return_value = response

        self.assertEqual(query_provider(provider, "web", "固始"), [])
        self.assertTrue(provider.last_error)

    def test_find_news_runs_all_routes_before_returning(self):
        search = _FakeSearch([ROW])
        rows = find_news(search, date(2026, 12, 16))

        self.assertEqual(len(search.queries), len(list(news_queries(date(2026, 12, 16)))))
        self.assertEqual(search.merged_calls, 0)
        self.assertEqual([row["url"] for row in rows], [ROW["url"]])

    def test_find_news_falls_back_to_merged_once_when_all_routes_empty(self):
        search = _FakeSearch([], merged=[ROW])
        rows = find_news(search, date(2026, 12, 16))

        self.assertEqual(search.merged_calls, 1)
        self.assertEqual([row["url"] for row in rows], [ROW["url"]])

    def test_find_news_falls_back_when_all_primary_results_are_filtered(self):
        stale = {**ROW, "url": "https://example.org/news/old", "published_on": "2020-01-01"}
        search = _FakeSearch([stale], merged=[ROW])
        rows = find_news(search, date(2026, 12, 16))

        self.assertEqual(search.merged_calls, 1)
        self.assertEqual([row["url"] for row in rows], [ROW["url"]])


class HistoryParsingTests(unittest.TestCase):
    def test_accepts_markdown_fenced_history_json(self):
        rows = parse_history_results('```json\n[{"year": 1949, "event": "重要事件"}]\n```')

        self.assertEqual(rows, [{"year": 1949, "event": "重要事件"}])


class CloudflareProviderTests(unittest.TestCase):
    def test_parses_chat_choices_content(self):
        provider = CloudflareProvider("key", "account")
        response = Mock()
        response.json.return_value = {"result": {"choices": [{"message": {"content": "[]"}}]}}
        self.assertEqual(provider._parse_response(response), "[]")

    def test_keeps_legacy_result_response(self):
        provider = CloudflareProvider("key", "account")
        response = Mock()
        response.json.return_value = {"result": {"response": "[]"}}
        self.assertEqual(provider._parse_response(response), "[]")


if __name__ == "__main__":
    unittest.main()
