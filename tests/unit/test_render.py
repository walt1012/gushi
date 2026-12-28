"""Tests for cover selection."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from gushi.infra import render
from gushi.infra.render import browser_section, render_stories
from gushi.models.notices import Notice


class SourceLinkTests(unittest.TestCase):
    def test_source_footer_links_to_original_report(self):
        story = Notice.from_input(
            {
                "title": "固始举行招聘会",
                "source": "河南县域经济网信阳频道",
                "url": "https://xy.henance.com/show-91094.html",
                "text": "固始举行招聘会。",
                "posted_on": "2026-12-25",
            }
        )

        for html in (render_stories([story]), browser_section(story, "news-1")):
            self.assertIn('href="https://xy.henance.com/show-91094.html"', html)
            self.assertIn("原文链接：</span><br>", html)
            self.assertIn(
                ">https://xy.henance.com/show-91094.html</a>", html
            )
            self.assertNotIn("xy.henance.com/show-91094.html</span>", html)
            self.assertIn("河南县域经济网信阳频道", html)
            self.assertIn("2026-12-25", html)


    def test_wechat_source_uses_short_link_label(self):
        story = Notice.from_input(
            {
                "title": "固始新闻",
                "source": "固始发布",
                "url": "https://mp.weixin.qq.com/s?__biz=abc&mid=1",
                "text": "固始新闻。",
                "posted_on": "2026-12-25",
            }
        )
        for html in (render_stories([story]), browser_section(story, "news-1")):
            self.assertIn(">点击查看原文</a>", html)
            self.assertNotIn("原文链接：", html)
            self.assertNotIn("__biz=abc", html.split("</a>", 1)[1])


class CoverCreditTests(unittest.TestCase):
    def test_credit_only_links_source_and_omits_missing_source(self):
        credit = render.cover_credit(
            {
                "title": "固始街景",
                "artist": "Unknown",
                "license": "CC BY-SA 4.0",
                "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
                "source_url": "https://commons.wikimedia.org/wiki/File:x.jpg",
            }
        )
        self.assertIn('href="https://commons.wikimedia.org/wiki/File:x.jpg"', credit)
        self.assertIn("封面照片：<br>", credit)
        self.assertIn(
            ">https://commons.wikimedia.org/wiki/File:x.jpg</a>", credit
        )
        self.assertNotIn("Unknown", credit)
        self.assertNotIn("裁切显示", credit)
        self.assertEqual(render.cover_credit({"title": "固始街景"}), "")


class CoverTests(unittest.TestCase):
    def test_cover_is_randomly_chosen_from_rotation_and_weekly_photos(self):
        rotation = {"file": "covers/a.jpg", "title": "A"}
        weekly = {"file": "covers/b.jpg", "title": "B"}
        catalog = {"rotation": [rotation], "weekly_photos": [weekly]}
        with TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "covers.json").write_text(json.dumps(catalog), encoding="utf-8")
            with (
                patch.object(render, "ASSETS", path),
                patch.object(render.random, "choice", return_value=weekly) as choice,
            ):
                cover = render.random_cover()
        self.assertEqual(cover["file"], "covers/b.jpg")
        self.assertEqual(choice.call_args.args[0], [rotation, weekly])


if __name__ == "__main__":
    unittest.main()
