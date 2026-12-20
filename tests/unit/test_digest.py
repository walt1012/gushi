"""Offline regression tests for the daily digest."""

import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import requests

from gushi.config import (
    DEFAULT_GEMINI_MODELS,
    GEMINI_ENDPOINT,
    KILO_ENDPOINT,
    MODEL_CANDIDATE_LIMIT,
    OPENROUTER_ENDPOINT,
    OPENROUTER_MODELS,
)
from gushi.models.drafts import (
    _editorial_provider_order,
    clean_draft_copy,
    editorial_models,
    prepare_drafts,
    supported_details,
)
from gushi.models.leads import editorial_pool, model_candidates
from gushi.pipeline import main
from gushi.search.base import MAX_CALLS, public_url
from gushi.search.qianfan import QUERIES, Search, find_news, news_queries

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


@patch("gushi.models.drafts.post_with_activity")
class EditorialProviderTests(unittest.TestCase):
    def setUp(self):
        limiter = Mock()
        limiter.acquire.return_value = 0
        rate_limit = patch("gushi.models.drafts._get_rate_limiter", return_value=limiter)
        rate_limit.start()
        self.addCleanup(rate_limit.stop)
        sleep = patch("time.sleep")
        sleep.start()
        self.addCleanup(sleep.stop)
        retries = patch("gushi.models.drafts.EDITORIAL_MAX_RETRIES", 0)
        retries.start()
        self.addCleanup(retries.stop)
        config = patch.dict(
            "os.environ", {"GEMINI_MODELS": "gemini-3.8-flash", "OPENROUTER_MODELS": ""}
        )
        config.start()
        self.addCleanup(config.stop)
        self.leads = [
            report(
                f"Title {i}",
                f"https://example.org/{i}",
                f"Source text for story {i} and its details.",
            )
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
        content = json.dumps({"items": rows})
        result.json.return_value = {"choices": [{"message": {"content": content}}]}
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

    @patch.dict("os.environ", {"EDITORIAL_PROVIDER_ORDER": "Kilo,OpenRouter,Kilo"})
    def test_custom_provider_order_preserves_explicit_entries(self, post):
        self.assertEqual(_editorial_provider_order(), ["Kilo", "OpenRouter", "Kilo"])

    @patch.dict("os.environ", {"GEMINI_MODELS": "", "GEMINI_MODEL": ""})
    def test_gemini_only_when_complete(self, post):
        post.return_value = self.reply(self.rows)
        drafts, status = self.generate()
        self.assertEqual(len(drafts), 7)
        post.assert_called_once()
        self.assertEqual(post.call_args.args[1], GEMINI_ENDPOINT)
        options = post.call_args.kwargs
        self.assertEqual(options["headers"]["Authorization"], "Bearer primary")
        self.assertFalse(options["allow_redirects"])
        self.assertEqual(options["connect_timeout"], 15)
        self.assertEqual(options["max_total"], 300.0)
        self.assertEqual(options["idle_timeout"], 30.0)
        self.assertEqual(options["json"]["model"], DEFAULT_GEMINI_MODELS[0])
        self.assertNotIn("provider", options["json"])
        self.assertIn("Google AI Studio", status)
        self.assertNotIn("OpenRouter", status)

    def test_timeout_retries_same_model_before_failover(self, post):
        with patch("gushi.models.drafts.EDITORIAL_MAX_RETRIES", 1):
            post.side_effect = [requests.Timeout(), self.reply(self.rows)]
            drafts, _ = self.generate()

        self.assertEqual(len(drafts), 7)
        self.assertEqual(post.call_count, 2)
        self.assertEqual([call.args[1] for call in post.call_args_list], [GEMINI_ENDPOINT] * 2)
        self.assertEqual(
            [call.kwargs["json"]["model"] for call in post.call_args_list],
            ["gemini-3.8-flash"] * 2,
        )

    @patch.dict(
        "os.environ",
        {
            "GEMINI_MODELS": "first,second\nfirst，third",
            "GEMINI_MODEL": "ignored",
            "OPENROUTER_MODELS": "backup-a\nbackup-b",
            "KILO_MODELS": "kilo-a\nkilo-b",
        },
    )
    def test_configured_priority(self, post):
        self.assertEqual(
            [m[3] for m in editorial_models("a", "b", "c")],
            ["kilo-a", "kilo-b", "first", "second", "third", "backup-a", "backup-b"],
        )
        post.side_effect = [
            requests.Timeout(),
            self.reply(self.rows[:3]),
            self.reply(self.rows[3:]),
        ]
        drafts, _ = self.generate()
        self.assertEqual([call.args[1] for call in post.call_args_list], [GEMINI_ENDPOINT] * 3)
        self.assertEqual([d["model"] for d in drafts.values()], ["second"] * 3 + ["third"] * 4)

    @patch.dict("os.environ", {"GEMINI_MODELS": "", "GEMINI_MODEL": "", "KILO_MODELS": ""})
    def test_default_order_before_openrouter(self, post):
        # 3 Gemini timeouts, 2 OpenRouter attempts (2nd fails validation), 3rd OpenRouter succeeds
        post.side_effect = [
            requests.Timeout(),
            requests.Timeout(),
            requests.Timeout(),
            self.reply(self.rows[:5]),
            self.reply(self.rows[5:]),  # 2nd OpenRouter - validation fails in test env
            self.reply(self.rows[5:]),  # 3rd OpenRouter (openrouter/free) - succeeds
        ]
        drafts, _ = self.generate()
        calls = post.call_args_list
        self.assertEqual(
            [c.kwargs["json"]["model"] for c in calls],
            [
                "gemini-4-hydrogen",
                "gemini-3.8-flash",
                "gemma-4-31b-it",
                "~z-ai/glm-latest:free",
                "nvidia/nemotron-3-ultra-550b-a55b:free",
                "openrouter/free",
            ],
        )
        self.assertEqual(
            [c.args[1] for c in calls], [GEMINI_ENDPOINT] * 3 + [OPENROUTER_ENDPOINT] * 3
        )
        self.assertNotIn("reasoning_effort", calls[2].kwargs["json"])
        self.assertEqual(len(drafts), 7)

    def test_invalid_evidence_only_resubmits_rejected_story(self, post):
        initial = [*self.rows[:6], {**self.rows[6], "evidence": "unsupported"}]
        post.side_effect = [self.reply(initial), self.reply([self.rows[6]])]
        drafts, _ = self.generate()
        self.assertEqual(post.call_count, 2)
        self.assertEqual(drafts[0]["provider"], "Google AI Studio")
        self.assertEqual(drafts[6]["provider"], "OpenRouter")
        self.assertEqual(post.call_args.args[1], OPENROUTER_ENDPOINT)
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer backup")
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["model"], OPENROUTER_MODELS[0][0])
        self.assertNotIn("reasoning_effort", payload)
        self.assertEqual([r["id"] for r in json.loads(payload["messages"][1]["content"])], [6])
        self.assertIn("Choose 1 distinct", payload["messages"][0]["content"])

    @patch("gushi.models.drafts.monotonic", side_effect=[100.0, 301.0])
    def test_editorial_total_timeout_is_configured(self, monotonic, post):
        drafts, status = self.generate()
        self.assertEqual(drafts, {})
        post.assert_not_called()
        self.assertIn("editorial total timeout", status)

    def test_rate_limit_timeout_and_malformed_response_fail_over(self, post):
        limited = Mock(status_code=429)
        limited.raise_for_status.side_effect = requests.HTTPError(response=limited)
        for failure in [limited, requests.Timeout(), Mock(status_code=200)]:
            with self.subTest(failure=failure):
                post.reset_mock()
                post.side_effect = [failure, self.reply(self.rows)]
                drafts, status = self.generate()
                self.assertEqual(len(drafts), 7)
                self.assertEqual(post.call_count, 2)
                self.assertEqual(drafts[0]["provider"], "OpenRouter")
                self.assertNotIn("Bearer", status)

    @patch.dict("os.environ", {"GEMINI_MODELS": "", "GEMINI_MODEL": "override-model"})
    def test_single_provider_and_no_keys(self, post):
        post.return_value = self.reply(self.rows)
        self.assertEqual(len(self.generate(backup="")[0]), 7)
        self.assertEqual(post.call_args.kwargs["json"]["model"], "override-model")
        self.assertEqual(len(self.generate(primary="")[0]), 7)
        self.assertEqual(post.call_args.args[1], OPENROUTER_ENDPOINT)
        self.assertEqual(self.generate("", "")[0], {})
        self.assertEqual(post.call_count, 2)

    def edition(self, leads, **settings):
        config = {
            "GEMINI_API_KEY": "primary",
            "OPENROUTER_API_KEY": "backup",
            "KILO_API_KEY": "kilo-key",
            "OPENROUTER_MODELS": "fallback",
            "DIGEST_NOTICE_TEXT": "",
            **settings,
        }
        with (
            TemporaryDirectory() as out,
            patch.dict("os.environ", config),
            patch("sys.argv", ["digest", "--date", str(DAY), "--redraft", "prior", "--out", out]),
            patch("gushi.pipeline.redraft.replay", return_value=([], leads, None)),
            patch("gushi.pipeline.confirmed_notices", return_value=([], [])),
        ):
            main()
            return json.loads((Path(out) / "edition.json").read_text(encoding="utf-8"))

    def test_alert_after_both_providers_fail(self, post):
        lead = {**self.leads[0], "text": self.leads[0]["text"] + " Additional facts."}
        # 3 Kilo models timeout, 1 Gemini timeout, 1 OpenRouter timeout, then empty reply
        post.side_effect = [requests.Timeout()] * 5 + [self.reply([])]
        self.assertTrue(self.edition([lead])["editorial_failed"])
        self.assertEqual(
            [c.args[1] for c in post.call_args_list],
            [KILO_ENDPOINT] * 3 + [GEMINI_ENDPOINT] + [OPENROUTER_ENDPOINT],
        )
        post.side_effect = [requests.Timeout(), self.reply(self.rows[:1])]
        edition = self.edition([lead])
        self.assertEqual(edition["providers"], {"Kilo": 1})
        self.assertFalse(edition["editorial_failed"])
        self.assertTrue(
            self.edition([lead], GEMINI_API_KEY="", OPENROUTER_API_KEY="", KILO_API_KEY="")[
                "editorial_failed"
            ]
        )

    def test_no_alert_when_public_editing_is_unnecessary(self, post):
        routine = report("会议召开", "https://example.org/routine", "Article text " * 6)
        self.assertFalse(self.edition([routine])["editorial_failed"])
        self.assertFalse(self.edition([])["editorial_failed"])
        post.assert_not_called()
        post.side_effect = requests.Timeout()
        self.assertFalse(
            self.edition([], DIGEST_NOTICE_TEXT="For review only. " * 6)["editorial_failed"]
        )

    def test_demo_masthead_and_alert(self, post):
        with TemporaryDirectory() as out, patch("sys.argv", ["digest", "--demo", "--out", out]):
            main()
            edition = json.loads((Path(out) / "edition.json").read_text(encoding="utf-8"))
            self.assertFalse(edition["editorial_failed"])
            self.assertTrue(edition["title"].startswith("固始生活 · "))
            for name in ("preview.html", "wechat.html"):
                html = (Path(out) / name).read_text(encoding="utf-8")
                self.assertIn(f"<title>{edition['title']}</title>", html)
                self.assertIn(">固始生活 · ", html)
            post.assert_not_called()


class SearchTests(unittest.TestCase):
    @patch("gushi.search.qianfan.post_with_activity")
    def test_site_scope_and_recency(self, post):
        search = Search("test")
        response = Mock()
        response.status_code = 200
        response.json.return_value = {
            "references": [
                {"url": "https://mp.weixin.qq.com/s/example"},
                {"url": "https://mp.weixin.qq.com.example.com/other"},
            ]
        }
        post.return_value = response
        self.assertEqual(len(search.query("wechat", "test")), 1)
        body = post.call_args.kwargs["json"]
        self.assertEqual(body["search_filter"]["match"]["site"], ["mp.weixin.qq.com"])
        self.assertEqual(body["search_recency_filter"], "week")
        self.assertEqual(public_url("http://www.example.com/p"), "https://www.example.com/p")
        for bad in ("https://example.org@localhost/x", "file:///etc/test", "https://127.0.0.1/x"):
            self.assertFalse(public_url(bad))

    def test_queries_and_budget(self):
        queries = list(news_queries(DAY))
        self.assertEqual({channel for channel, _ in queries}, {"web", "wechat", "douyin"})
        self.assertEqual(len(queries), 4)
        self.assertLessEqual(len(queries) + 4, MAX_CALLS)
        search = Search("test")
        search.session = Mock()
        search.calls = MAX_CALLS
        self.assertFalse(search.query("web", "test"))
        search.session.post.assert_not_called()

    @patch("gushi.search.qianfan.article_body", return_value="")
    def test_social_and_unreadable_results_stay_out_of_the_draft(self, fetch):
        search = Mock(spec=["query"])
        search.query.return_value = [
            report("固始新闻", "https://www.douyin.com/note/1", "x" * 92),
            report("固始公告", "https://mp.weixin.qq.com/s/2", "x" * 92),
            report("外地消息", "https://example.org/3", "x" * 92),
            report("固始旧闻", "https://example.org/4", "x" * 92, "2026-12-09"),
        ]
        rows = find_news(search, DAY)
        self.assertEqual(len(rows), 2)
        fetch.assert_called_once_with("https://mp.weixin.qq.com/s/2")
        self.assertEqual(model_candidates(rows, []), [])

    def test_reprints_and_same_title_different_projects(self):
        text = " ".join(f"word{i}" for i in range(60))
        title = "固始县水利局政府采购意向"
        leads = [
            report("First", "https://example.org/1", text),
            report("Reprint", "https://example.org/2", text),
            report(title, "https://example.org/3", text + " 备注 1 供水管网"),
            report(title, "https://example.org/4", text + " 备注 1 渡槽维修"),
        ]
        self.assertEqual(model_candidates(leads, []), [0, 2, 3])

    def test_distinct_topics(self):
        titles = ["道路除雪", "城管清雪", "雪天送热饭", "调研时强调", "直播招聘"]
        rows = [report(t, f"https://example.org/{i}", "x" * 90) for i, t in enumerate(titles)]
        selected = editorial_pool(rows, list(range(len(rows))))
        self.assertEqual(set(selected), {0, 2, 4})

    def test_drafts_cannot_borrow_places_or_make_up_totals(self):
        source = {"headline": "就业", "body": "12月15日，54家企业提供1365个岗位。"}
        self.assertTrue(supported_details("54家企业招聘", ["共有1365个岗位"], source))
        self.assertFalse(supported_details("三场招聘", ["累计3900个岗位"], source))
        self.assertFalse(supported_details("徐集镇招聘", ["提供1365个岗位"], source))
        self.assertFalse(supported_details("雪夜招聘", ["提供1365个岗位"], source))

    def test_quote_and_registration_cleanup(self):
        source = "她说，孩子没事就好。"
        self.assertEqual(
            clean_draft_copy("她说：“孩子没事就好”。", source), "她说：“孩子没事就好”。"
        )
        self.assertEqual(clean_draft_copy("她说：“孩子平安就好”。", source), "她说，孩子平安就好。")
        self.assertEqual(
            clean_draft_copy("企业收到罚单。注册地址在小区。", source), "企业收到罚单。"
        )

    def test_cap(self):
        leads = [report(f"Title {i}", f"https://example.org/{i}", str(i) * 55) for i in range(35)]
        self.assertEqual(len(model_candidates(leads, [])), MODEL_CANDIDATE_LIMIT)



if __name__ == "__main__":
    unittest.main()
