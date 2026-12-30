"""Regression tests for the story archive and repeat filtering."""

import json
import subprocess
import unittest
from datetime import date, timedelta
from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

from gushi.infra.utils import canonical_url
from gushi.models.leads import model_candidates
from gushi.models.story_index import filter_new_leads
from gushi.services.story_history import FILENAME, StoryIndex, previous, restore

DAY = date(2026, 12, 16)
BODY = "县总工会举行线上招聘会，54家企业提供1365个岗位，求职者可以在直播间咨询工资、工作地点和招聘要求。"
ROW = {
    "day": "2026-12-15",
    "url": "https://example.org/news?id=7",
    "title": "固始县总工会直播招聘",
    "headline": "54家企业提供1365个岗位",
    "excerpt": BODY,
    "copy": BODY,
}


def report(title, url, text):
    return {
        "title": title,
        "url": url,
        "text": text,
        "published_on": str(DAY),
        "source": "Example",
        "feed": "Example",
        "detail": "article_read",
    }


def zipped(name, data):
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr(name, json.dumps(data))
    return stream.getvalue()


class StoryTests(unittest.TestCase):
    def test_normalized_links_titles_reprints_and_new_events(self):
        index = StoryIndex([ROW])
        other = "另一篇原创报道。" * 10
        rows = [
            report("Same URL", "https://www.example.org/news?utm_source=share&id=7#detail", other),
            report("县总工会：直播招聘！", "https://example.org/2", other),
            report("Reprint", "https://example.org/3", "据当地媒体报道，" + BODY),
            report("Another article", "https://example.org/news?id=8", other),
        ]
        kept, skipped = filter_new_leads(rows, index, DAY)
        self.assertEqual(skipped, 3)
        self.assertEqual(model_candidates(kept, []), [0])
        self.assertIsNone(index.match(ROW["url"], ROW["title"], BODY, cancelled=True))
        self.assertEqual(
            canonical_url("https://mp.weixin.qq.com/s/abc?scene=10"),
            canonical_url("https://mp.weixin.qq.com/s/abc"),
        )
        self.assertNotEqual(
            canonical_url("https://mp.weixin.qq.com/s?mid=1&idx=1"),
            canonical_url("https://mp.weixin.qq.com/s?mid=1&idx=2"),
        )
        self.assertEqual(
            canonical_url(
                "https://mp.weixin.qq.com/s?__biz=MzA=&mid=1&idx=1&sn=abc"
                "&chksm=old&scene=21&token=111&lang=zh_CN"
            ),
            canonical_url(
                "https://mp.weixin.qq.com/s?__biz=MzA=&mid=1&idx=1&sn=abc"
                "&chksm=new&scene=10&token=222&lang=zh_CN"
            ),
        )

    def test_wechat_url_dedupes_across_changing_tracking_params(self):
        old = (
            "https://mp.weixin.qq.com/s?__biz=MzA=&mid=1&idx=1&sn=abc"
            "&chksm=old&scene=21&token=111&lang=zh_CN"
        )
        new = (
            "https://mp.weixin.qq.com/s?__biz=MzA=&mid=1&idx=1&sn=abc"
            "&chksm=new&scene=10&token=222&lang=zh_CN"
        )
        index = StoryIndex([{**ROW, "day": "2026-12-15", "url": old}])

        kept, skipped = filter_new_leads(
            [report("other title", new, "other text")], index, DAY
        )

        self.assertEqual(skipped, 1)
        self.assertEqual(kept, [])

    def test_procurement_and_window(self):
        title = "固始县水利局政府采购意向"
        index = StoryIndex([{**ROW, "title": title, "excerpt": "供水管网"}])
        self.assertIsNone(index.match("https://example.org/new", title, "渡槽维修"))
        records = [{**ROW, "day": str(DAY - timedelta(days=n))} for n in [0, 1, 14, 15]]
        self.assertEqual(previous(records, DAY), records[1:3])

    @patch.dict("os.environ", {"GITHUB_REPOSITORY": "example/news"})
    @patch("gushi.services.story_history.subprocess.check_output")
    def test_restore_skips_demo_and_reads_latest_successful_archive(self, gh):
        runs = [
            {"databaseId": i, "event": "workflow_dispatch", "createdAt": f"2026-12-1{i}T01:00:00Z"}
            for i in (1, 2)
        ]
        gh.side_effect = [
            json.dumps(runs),
            json.dumps({"artifacts": [{"id": 22, "name": "gushi-digest-2-1", "expired": False}]}),
            zipped("edition.json", {"demo": True}),
            json.dumps({"artifacts": [{"id": 11, "name": "gushi-stories-1-1", "expired": False}]}),
            zipped(FILENAME, [ROW]),
        ]
        self.assertEqual(restore(DAY, "main"), [ROW])
        self.assertIn("success", gh.call_args_list[0].args[0])
        self.assertIn("main", gh.call_args_list[0].args[0])

    @patch.dict("os.environ", {"GITHUB_REPOSITORY": "example/news"})
    @patch("gushi.services.story_history.subprocess.check_output")
    def test_restore_dedupes_overlapping_history_archives(self, gh):
        runs = [
            {"databaseId": 2, "event": "workflow_dispatch", "createdAt": "2026-12-12T01:00:00Z"},
            {"databaseId": 1, "event": "workflow_dispatch", "createdAt": "2026-12-11T01:00:00Z"},
        ]
        other = {**ROW, "day": "2026-12-14", "url": "https://example.org/other"}
        gh.side_effect = [
            json.dumps(runs),
            json.dumps({"artifacts": [{"id": 22, "name": "gushi-stories-2-1", "expired": False}]}),
            zipped(FILENAME, [ROW, other]),
            json.dumps({"artifacts": [{"id": 11, "name": "gushi-stories-1-1", "expired": False}]}),
            zipped(FILENAME, [ROW]),
        ]

        restored = restore(DAY, "main")

        self.assertEqual(len(restored), 2)
        self.assertEqual({row["url"] for row in restored}, {ROW["url"], other["url"]})

    @patch.dict("os.environ", {"GITHUB_REPOSITORY": "example/news"})
    @patch("gushi.services.story_history.subprocess.check_output")
    def test_restore_continues_after_single_run_api_failure(self, gh):
        runs = [
            {"databaseId": 2, "event": "workflow_dispatch", "createdAt": "2026-12-12T01:00:00Z"},
            {"databaseId": 1, "event": "workflow_dispatch", "createdAt": "2026-12-11T01:00:00Z"},
        ]
        gh.side_effect = [
            json.dumps(runs),
            subprocess.CalledProcessError(1, ["gh"]),
            json.dumps({"artifacts": [{"id": 11, "name": "gushi-stories-1-1", "expired": False}]}),
            zipped(FILENAME, [ROW]),
        ]
        self.assertEqual(restore(DAY, "main"), [ROW])
