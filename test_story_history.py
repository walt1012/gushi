"""Regression tests for the story archive and repeat filtering."""

import json
import unittest
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from gushi.common.urls import canonical_url
from gushi.digest.app import main
from gushi.digest.drafting import prepare_drafts
from gushi.digest.editorial import model_candidates
from gushi.digest.history import FILENAME, StoryIndex, previous
from gushi.digest.history_archive import restore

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
        self.assertEqual(model_candidates(rows, [], index), [3])
        self.assertEqual(set(index.excluded), {0, 1, 2})
        self.assertIsNone(index.match(ROW["url"], ROW["title"], BODY, cancelled=True))
        self.assertEqual(
            canonical_url("https://mp.weixin.qq.com/s/abc?scene=10"),
            canonical_url("https://mp.weixin.qq.com/s/abc"),
        )
        self.assertNotEqual(
            canonical_url("https://mp.weixin.qq.com/s?mid=1&idx=1"),
            canonical_url("https://mp.weixin.qq.com/s?mid=1&idx=2"),
        )

    def test_procurement_and_window(self):
        title = "固始县水利局政府采购意向"
        index = StoryIndex([{**ROW, "title": title, "excerpt": "供水管网"}])
        self.assertIsNone(index.match("https://example.org/new", title, "渡槽维修"))
        records = [{**ROW, "day": str(DAY - timedelta(days=n))} for n in [0, 1, 30, 31]]
        self.assertEqual(previous(records, DAY), records[1:3])

    @patch("gushi.digest.drafting.drafts_from_chat")
    def test_repeat_after_editing_and_reserve(self, chat):
        rows = [report(str(i), f"https://example.org/{i}", "Candidate " * 10) for i in range(2)]
        chat.return_value = (
            {
                0: {"headline": ROW["headline"], "paragraphs": ["Rewritten"]},
                1: {"headline": "Fresh", "paragraphs": ["Original"]},
            },
            "ok",
        )
        index = StoryIndex([ROW])
        drafts, _ = prepare_drafts(
            rows,
            [],
            DAY,
            [0, 1],
            gemini_key="test",
            openrouter_key="",
            kilo_key="",
            seen_stories=index,
        )
        self.assertEqual(list(drafts), [1])
        self.assertEqual(index.excluded, {0: ROW["day"]})
        payload = chat.call_args.args[3]
        self.assertIn(
            ROW["headline"], json.loads(payload["messages"][1]["content"])["already_covered"]
        )

    @patch("gushi.digest.drafting.requests.post")
    @patch("gushi.digest.app.collect", return_value=([], []))
    @patch.dict("os.environ", {"QIANFAN_API_KEY": "", "DIGEST_NOTICE_TEXT": ""})
    def test_same_day_rebuild_and_next_day_repeats_only(self, collect, post):
        notice = {
            "title": ROW["title"],
            "url": ROW["url"],
            "text": BODY,
            "source": "Example",
            "posted_on": ROW["day"],
        }
        with (
            TemporaryDirectory() as folder,
            patch("gushi.digest.app.load_list", wraps=self.load_files(notice)),
        ):
            path = Path(folder)
            for day, count in [(ROW["day"], 1), (ROW["day"], 1), (str(DAY), 0)]:
                with patch("sys.argv", ["digest", "--date", day, "--out", folder]):
                    main()
                edition = json.loads((path / "edition.json").read_text(encoding="utf-8"))
                self.assertEqual(edition["entries"], count)
                self.assertFalse(edition["editorial_failed"])
                self.assertEqual(len(json.loads((path / FILENAME).read_text(encoding="utf-8"))), 1)
            self.assertEqual(edition["duplicates"], 1)
            post.assert_not_called()

    @staticmethod
    def load_files(notice):
        from gushi.digest.app import load_list

        return lambda path: [notice] if path.name == "inbox.json" else load_list(path)

    @patch.dict("os.environ", {"GITHUB_REPOSITORY": "example/news"})
    @patch("gushi.digest.history_archive.subprocess.check_output")
    def test_restore_skips_demo_and_reads_latest_successful_archive(self, gh):
        def zipped(name, data):
            stream = BytesIO()
            with ZipFile(stream, "w") as archive:
                archive.writestr(name, json.dumps(data))
            return stream.getvalue()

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
