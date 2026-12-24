"""Offline regression tests for the daily digest."""

import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import requests

from gushi.infra.config import GEMINI_ENDPOINT, KILO_ENDPOINT, OPENROUTER_ENDPOINT
from gushi.infra.providers import MAX_CALLS
from gushi.infra.providers import QianfanSearch as Search
from gushi.models.drafts import DEFAULT_GEMINI_MODELS, prepare_drafts, supported_details
from gushi.models.leads import editorial_pool, model_candidates
from gushi.pipeline import main
from gushi.services.news_discovery import news_queries

DAY = date(2026, 12, 16)


def report(title, url, text, published="2026-12-15"):
    return {
        "title": title,
        "url": url,
        "published_on": published,
        "text": text,
        "host": url.split("/")[2],
        "source": "Example",
        "feed": "Example",
        "detail": "article_read",
    }


@patch("gushi.models.drafts.requests.post")
class EditorialProviderTests(unittest.TestCase):
    def setUp(self):
        from gushi.models.drafts import reset_rate_limiters

        reset_rate_limiters()
        self.leads = [
            report(f"Title {i}", f"https://example.org/{i}", f"Source text for story {i}.")
            for i in range(7)
        ]
        self.rows = [
            {
                "id": i,
                "headline": f"Story {i}",
                "evidence": f"Source text for story {i}",
                "paragraphs": [f"This is story {i}."],
            }
            for i in range(7)
        ]

    @staticmethod
    def reply(rows):
        result = Mock(status_code=200)
        result.json.return_value = {
            "choices": [{"message": {"content": json.dumps({"items": rows})}}]
        }
        return result

    def generate(self, primary="primary", backup="backup", kilo=""):
        return prepare_drafts(
            self.leads,
            [],
            DAY,
            list(range(7)),
            gemini_key=primary,
            openrouter_key=backup,
            kilo_key=kilo,
        )

    def test_gemini_only_when_complete(self, post):
        post.return_value = self.reply(self.rows)
        drafts, status = self.generate()
        self.assertEqual(len(drafts), 7)
        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], GEMINI_ENDPOINT)
        self.assertEqual(post.call_args.kwargs["json"]["model"], DEFAULT_GEMINI_MODELS[0])
        self.assertNotIn("OpenRouter", status)

    def test_configured_priority(self, post):
        post.side_effect = [
            requests.Timeout(),
            requests.Timeout(),
            self.reply(self.rows[:3]),
        ]
        drafts, _ = self.generate(kilo="kilo-test-key")
        self.assertEqual(
            [call.args[0] for call in post.call_args_list],
            [KILO_ENDPOINT] + [GEMINI_ENDPOINT] + [OPENROUTER_ENDPOINT],
        )
        self.assertEqual([d["model"] for d in drafts.values()], ["openrouter/free"] * 3)

    def test_default_order_before_openrouter(self, post):
        post.side_effect = [requests.Timeout(), requests.Timeout()]
        drafts, _ = self.generate()
        calls = post.call_args_list
        self.assertEqual(
            [c.kwargs["json"]["model"] for c in calls],
            ["gemini-3.8-flash", "openrouter/free"],
        )
        self.assertEqual([c.args[0] for c in calls], [GEMINI_ENDPOINT, OPENROUTER_ENDPOINT])
        self.assertEqual(len(drafts), 0)

    def test_invalid_evidence_only_resubmits_rejected_story(self, post):
        initial = [*self.rows[:6], {**self.rows[6], "evidence": "unsupported"}]
        post.side_effect = [self.reply(initial)]
        drafts, _ = self.generate()
        self.assertEqual(post.call_count, 1)
        self.assertEqual(len(drafts), 7)
        self.assertEqual(drafts[0]["provider"], "Google AI Studio")

    def test_rate_limit_and_timeout_fail_over(self, post):
        limited = Mock(status_code=429)
        limited.raise_for_status.side_effect = requests.HTTPError(response=limited)
        self.reply(self.rows)
        for failure in [limited, requests.Timeout()]:
            post.reset_mock()
            post.side_effect = [failure, self.reply(self.rows)]
            drafts, _ = self.generate()
            self.assertEqual(len(drafts), 7)
            self.assertEqual(post.call_count, 2)

    def test_single_provider_and_no_keys(self, post):
        post.return_value = self.reply(self.rows)
        self.assertEqual(len(self.generate(backup="")[0]), 7)
        self.assertEqual(post.call_args.kwargs["json"]["model"], "gemini-3.8-flash")
        self.assertEqual(len(self.generate(primary="")[0]), 7)
        self.assertEqual(post.call_args.args[0], OPENROUTER_ENDPOINT)
        self.assertEqual(self.generate("", "")[0], {})
        self.assertEqual(post.call_count, 2)

    def edition(self, leads, **settings):
        config = {
            "GEMINI_API_KEY": "primary",
            "OPENROUTER_API_KEY": "backup",
            "KILO_API_KEY": "kilo-key",
            "KILO_MODELS": "kilo-a\nkilo-b",
            "OPENROUTER_MODELS": "fallback",
            "DIGEST_NOTICE_TEXT": "",
            **settings,
        }
        with (
            TemporaryDirectory() as out,
            patch.dict("os.environ", config),
            patch("sys.argv", ["digest", "--date", str(DAY), "--redraft", "prior", "--out", out]),
            patch("gushi.pipeline._replay", return_value=([], leads, None)),
            patch("gushi.models.notices.confirmed_notices", return_value=([], [])),
        ):
            main()
            return json.loads((Path(out) / "edition.json").read_text(encoding="utf-8"))

    def test_alert_after_all_providers_fail(self, post):
        lead = {**self.leads[0], "text": self.leads[0]["text"] + " " + "x" * 60}
        post.side_effect = [requests.Timeout()] * 4
        self.assertTrue(self.edition([lead])["editorial_failed"])
        self.assertEqual(
            [call.args[0] for call in post.call_args_list],
            [KILO_ENDPOINT] * 2 + [GEMINI_ENDPOINT] + [OPENROUTER_ENDPOINT],
        )
        post.side_effect = [
            requests.Timeout(),
            requests.Timeout(),
            requests.Timeout(),
            self.reply(self.rows[:1]),
        ]
        edition = self.edition([lead])
        self.assertEqual(edition["providers"], {"OpenRouter": 1})
        self.assertFalse(edition["editorial_failed"])

    def test_no_alert_when_public_editing_unnecessary(self, post):
        self.assertFalse(self.edition([])["editorial_failed"])
        post.assert_not_called()
        post.side_effect = requests.Timeout()
        self.assertFalse(
            self.edition([], DIGEST_NOTICE_TEXT="For review only. " * 6)["editorial_failed"]
        )

    def test_demo_masthead(self, post):
        with TemporaryDirectory() as out, patch("sys.argv", ["digest", "--date", "2026-12-15", "--out", out]):
            main()
            edition = json.loads((Path(out) / "edition.json").read_text(encoding="utf-8"))
            self.assertFalse(edition["editorial_failed"])
            self.assertTrue(edition["title"].startswith("固始生活 · "))
            post.assert_not_called()


class SearchTests(unittest.TestCase):
    def test_site_scope_and_recency(self):
        search = Search("test")
        search.session = Mock()
        response = search.session.post.return_value
        response.status_code = 200
        response.json.return_value = {"references": [{"url": "https://mp.weixin.qq.com/s/example"}]}
        response.iter_content.return_value = [b'{"references": []}']
        self.assertEqual(len(search.query("wechat", "test")), 1)
        body = search.session.post.call_args.kwargs["json"]
        self.assertEqual(body["search_filter"]["match"]["site"], ["mp.weixin.qq.com"])
        self.assertEqual(body["search_recency_filter"], "week")

    def test_queries_and_budget(self):
        queries = list(news_queries(DAY))
        self.assertEqual({channel for channel, _ in queries}, {"web", "wechat", "douyin"})
        self.assertLessEqual(len(queries) + 4, MAX_CALLS)

    def test_model_candidates_filters_duplicates(self):
        text = " ".join(f"word{i}" for i in range(60))
        leads = [
            report("First", "https://example.org/1", text),
            report("Reprint", "https://example.org/2", text),
        ]
        self.assertEqual(model_candidates(leads, []), [0])

    def test_editorial_pool_limits_topics(self):
        titles = ["道路除雪", "城管清雪", "雪天送热饭", "调研时强调", "直播招聘"]
        rows = [report(t, f"https://example.org/{i}", "x" * 90) for i, t in enumerate(titles)]
        selected = editorial_pool(rows, list(range(len(rows))))
        self.assertEqual(set(selected), {0, 1, 2, 3, 4})

    def test_candidate_cap(self):
        leads = [report(f"Title {i}", f"https://example.org/{i}", str(i) * 55) for i in range(35)]
        self.assertEqual(len(model_candidates(leads, [])), 30)

    def test_supported_details(self):
        source = {"headline": "就业", "body": "12月15日，54家企业提供1365个岗位。"}
        self.assertTrue(supported_details("54家企业招聘", ["共有1365个岗位"], source))
        self.assertFalse(supported_details("三场招聘", ["累计3900个岗位"], source))


if __name__ == "__main__":
    unittest.main()
