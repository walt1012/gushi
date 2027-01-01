"""Offline regression tests for the daily digest."""

import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import requests

from gushi.models.drafts import supported_details
from gushi.models.leads import editorial_pool, model_candidates, township_of
from gushi.pipeline import main
from gushi.providers import (
    GEMINI_ENDPOINT,
    GEMINI_MODEL,
    KILO_ENDPOINT,
    OPENROUTER_ENDPOINT,
    QianfanProvider,
)
from gushi.services.editorial import _parse_draft_response, prepare_drafts
from gushi.services.search.discovery import news_queries
from gushi.services.search.query import query_provider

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


@patch("gushi.providers.base.post_with_timeout")
class EditorialProviderTests(unittest.TestCase):
    def setUp(self):
        from gushi.utils.ratelimit import reset_shared_rate_limiters

        reset_shared_rate_limiters()
        self.leads = [
            report(f"Title {i}", f"https://example.org/{i}", f"Source text for story {i}.")
            for i in range(7)
        ]
        stories = [
            "社区举办健康义诊活动，居民在现场咨询医生并领取宣传手册，活动持续三天。",
            "学校组织学生开展科技创新比赛，参赛作品涵盖机器人编程和环保设计，吸引家长参观。",
            "水利部门启动河道清淤工程，施工机械在两岸有序作业，工程预计月底前完成验收。",
            "农业合作社引进新型收割设备，帮助农户提高秋收效率，并开展安全操作培训。",
            "供电公司安排线路检修，工作人员逐段排查隐患，保障居民冬季用电稳定可靠。",
            "公交公司新增两条城乡线路，方便沿线村民前往县城就医和购买生活用品。",
            "文化馆举办非遗手工艺展览，剪纸和竹编传承人现场演示技法，吸引众多游客体验。",
        ]
        self.rows = [
            {
                "id": i,
                "headline": f"Story {i}",
                "evidence": f"Source text for story {i}",
                "paragraphs": [story],
            }
            for i, story in enumerate(stories)
        ]

    @staticmethod
    def reply(rows):
        result = Mock(status_code=200)
        result.json.return_value = {
            "choices": [{"message": {"content": json.dumps({"items": rows})}}]
        }
        return result

    def generate(self, primary="primary", backup="backup", kilo=""):
        keys = {
            "GEMINI_API_KEY": primary,
            "OPENROUTER_API_KEY": backup,
            "KILO_API_KEY": kilo,
        }
        with patch.dict("os.environ", keys):
            return prepare_drafts(self.leads, [], DAY, list(range(7)))

    def test_gemini_only_when_complete(self, post):
        post.return_value = self.reply(self.rows)
        outcome = self.generate()
        drafts, status = outcome.drafts, outcome.status
        self.assertEqual(len(drafts), 7)
        post.assert_called_once()
        self.assertEqual(post.call_args.args[1], GEMINI_ENDPOINT)
        self.assertEqual(post.call_args.kwargs["json"]["model"], GEMINI_MODEL)
        self.assertNotIn("OpenRouter", status)

    def test_configured_priority(self, post):
        post.side_effect = [
            requests.Timeout(),
            requests.Timeout(),
            self.reply(self.rows[:3]),
        ]
        drafts = self.generate(kilo="kilo-test-key").drafts
        self.assertEqual(
            [call.args[1] for call in post.call_args_list],
            [GEMINI_ENDPOINT, OPENROUTER_ENDPOINT, KILO_ENDPOINT],
        )
        self.assertEqual([d["model"] for d in drafts.values()], ["kilo-auto/free"] * 3)

    def test_default_order_before_openrouter(self, post):
        post.side_effect = [requests.Timeout(), requests.Timeout(), requests.Timeout()]
        with self.assertRaises(RuntimeError):
            self.generate(kilo="kilo-test-key")
        calls = post.call_args_list
        self.assertEqual(
            [c.kwargs["json"]["model"] for c in calls],
            ["gemini-3.8-flash", "openrouter/free", "kilo-auto/free"],
        )
        self.assertEqual(
            [c.args[1] for c in calls],
            [GEMINI_ENDPOINT, OPENROUTER_ENDPOINT, KILO_ENDPOINT],
        )

    def test_successful_provider_stops_further_llm_requests(self, post):
        initial = [*self.rows[:6], {**self.rows[6], "evidence": "unsupported"}]
        post.side_effect = [self.reply(initial), self.reply([self.rows[6]])]
        drafts = self.generate().drafts
        self.assertEqual(post.call_count, 1)
        self.assertEqual(len(drafts), 6)
        self.assertEqual(drafts[0]["provider"], "Google AI Studio")

    def test_rate_limit_and_timeout_fail_over(self, post):
        limited = Mock(status_code=429)
        limited.raise_for_status.side_effect = requests.HTTPError(response=limited)
        for failure in [limited, requests.Timeout()]:
            post.reset_mock()
            post.side_effect = [failure, self.reply(self.rows)]
            drafts = self.generate().drafts
            self.assertEqual(len(drafts), 7)
            self.assertEqual(post.call_count, 2)

    def test_default_model_used_regardless_of_keys(self, post):
        post.return_value = self.reply(self.rows)
        drafts = self.generate(primary="", backup="", kilo="").drafts
        self.assertEqual(len(drafts), 7)
        self.assertEqual(post.call_args.args[1], GEMINI_ENDPOINT)
        self.assertEqual(post.call_args.kwargs["json"]["model"], GEMINI_MODEL)

    def edition(self, leads, **settings):
        config = {
            "GEMINI_API_KEY": "primary",
            "OPENROUTER_API_KEY": "backup",
            "KILO_API_KEY": "kilo-key",
            "DIGEST_NOTICE_TEXT": "",
            **settings,
        }
        with (
            TemporaryDirectory() as out,
            patch.dict("os.environ", config),
            patch("sys.argv", ["digest", "--date", str(DAY), "--out", out]),
            patch(
                "gushi.pipeline._run_search_phase",
                return_value=([], leads, None, {}, 0),
            ),
            patch("gushi.models.notices.confirmed_notices", return_value=([], [])),
        ):
            main()
            return json.loads((Path(out) / "edition.json").read_text(encoding="utf-8"))

    def test_editorial_with_no_leads_fails_fast(self, post):
        with self.assertRaises((RuntimeError, SystemExit)):
            self.edition([])
        post.assert_not_called()


class SearchTests(unittest.TestCase):
    def test_site_scope_and_recency(self):
        search = QianfanProvider("test")
        search.session = Mock()
        response = search.session.post.return_value
        response.status_code = 200
        response.json.return_value = {"references": [{"url": "https://mp.weixin.qq.com/s/example"}]}
        response.iter_content.return_value = [b'{"references": []}']
        self.assertEqual(len(query_provider(search, "wechat", "test")), 1)
        body = search.session.post.call_args.kwargs["json"]
        self.assertEqual(body["search_filter"]["match"]["site"], ["mp.weixin.qq.com"])
        self.assertEqual(body["search_recency_filter"], "week")

    def test_queries_and_budget(self):
        queries = list(news_queries(DAY))
        self.assertEqual({channel for channel, _ in queries}, {"web", "wechat", "douyin"})

    def test_model_candidates_filters_duplicates(self):
        text = " ".join(f"word{i}" for i in range(60))
        leads = [
            report("First", "https://example.org/1", text),
            report("Reprint", "https://example.org/2", text),
        ]
        self.assertEqual(model_candidates(leads, []), [0])

    def test_douyin_leads_are_eligible_but_capped_in_pool(self):
        lead = report(
            "固始现场视频",
            "https://www.douyin.com/video/1",
            "固始县今天举行现场活动，市民参与积极，现场气氛热烈，活动持续四天，吸引众多当地居民前来参加。",
        )
        lead["channel"] = "douyin"
        self.assertEqual(model_candidates([lead], []), [0])

        leads = [
            report(
                f"固始现场视频{i}",
                f"https://www.douyin.com/video/{i}",
                "固始县今天举行现场活动，市民参与积极，现场气氛热烈，活动持续三天，吸引众多当地居民前来参加。"
                + "x" * (i * 20),
            )
            for i in range(3)
        ]
        for row in leads:
            row["channel"] = "douyin"
        self.assertEqual(len(editorial_pool(leads, [0, 1, 2])), 2)

    def test_editorial_pool_limits_topics(self):
        titles = ["道路除雪", "城管清雪", "雪天送热饭", "调研时强调", "直播招聘"]
        rows = [report(t, f"https://example.org/{i}", "x" * 90) for i, t in enumerate(titles)]
        for i, row in enumerate(rows):
            row["feed"] = f"站点{i}"
        selected = editorial_pool(rows, list(range(len(rows))))
        self.assertEqual(set(selected), {0, 2, 3, 4})

    def test_editorial_pool_limits_repeated_township(self):
        rows = [
            report(f"杨集乡新闻{i}", f"https://example.org/{i}", "x" * 90) for i in range(4)
        ] + [
            report(f"其他乡镇新闻{i}", f"https://example.org/other/{i}", "x" * 90) for i in range(3)
        ]

        selected = editorial_pool(rows, list(range(len(rows))))
        yangji = [i for i in selected if "杨集乡" in rows[i]["title"]]

        self.assertEqual(len(yangji), 2)

    def test_editorial_pool_limits_repeated_feed(self):
        rows = [report(f"县级新闻{i}", f"https://example.org/{i}", "x" * 90) for i in range(4)]
        for row in rows:
            row["feed"] = "同一站点"
        for i in range(5):
            row = report(f"其他站点新闻{i}", f"https://example.org/other/{i}", "x" * 90)
            row["feed"] = f"站点{i}"
            rows.append(row)

        selected = editorial_pool(rows, list(range(len(rows))))
        same_feed = [i for i in selected if rows[i]["feed"] == "同一站点"]

        self.assertEqual(len(same_feed), 2)

    def test_township_of_detects_generic_place_names(self):
        self.assertEqual(township_of({"title": "李岗村道路施工", "text": ""}), "李岗村")
        self.assertEqual(township_of({"title": "返乡人员座谈会", "text": ""}), "")

    def test_editorial_pool_keeps_one_recruitment_story(self):
        rows = [
            report("固始举办招聘会", "https://example.org/1", "x" * 90),
            report("某企业招工信息", "https://example.org/2", "x" * 90),
            report("道路施工提醒", "https://example.org/3", "x" * 90),
        ]
        selected = editorial_pool(rows, [0, 1, 2])
        self.assertEqual(len(selected), 2)

    def test_candidate_cap(self):
        leads = [report(f"Title {i}", f"https://example.org/{i}", str(i) * 55) for i in range(35)]
        self.assertEqual(len(model_candidates(leads, [])), 30)

    def test_supported_details(self):
        source = {"headline": "就业", "body": "12月15日，54家企业提供1365个岗位。"}
        self.assertTrue(supported_details("54家企业招聘", ["共有1365个岗位"], source))
        self.assertFalse(supported_details("三场招聘", ["累计3900个岗位"], source))


class EditorialDraftValidationTests(unittest.TestCase):
    def test_short_filler_draft_is_rejected(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "items": [
                                    {
                                        "id": 0,
                                        "headline": "招聘信息可按政府官网与公告渠道查",
                                        "paragraphs": ["备用信息。"],
                                        "evidence": "招聘信息可按政府官网",
                                    }
                                ]
                            },
                            ensure_ascii=False,
                        )
                    }
                }
            ]
        }
        body = "招聘信息可按政府官网与公告渠道查，具体岗位请查看官网。"
        drafts, status = _parse_draft_response(response, {0: {"body": body}})
        self.assertEqual(drafts, {})
        self.assertEqual(status, "No drafts passed the format check")

    def test_non_list_items_and_non_dict_reply_do_not_crash(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"choices": [{"message": {"content": '{"items": null}'}}]}
        drafts, status = _parse_draft_response(response, {})
        self.assertEqual(drafts, {})
        self.assertEqual(status, "Response parse error: TypeError")

        response.json.return_value = ["not", "a", "dict"]
        drafts, status = _parse_draft_response(response, {})
        self.assertEqual(drafts, {})
        self.assertEqual(status, "Response parse error: TypeError")


if __name__ == "__main__":
    unittest.main()
