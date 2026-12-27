"""Tests for article fetching helpers."""

import unittest

from bs4 import BeautifulSoup

from gushi.services.fetch import _published_date, _wechat_account


class WeChatAccountTests(unittest.TestCase):
    def test_extracts_account_name_from_meta(self):
        page = BeautifulSoup(
            '<meta property="og:article:author" content="固始发布"><div id="js_content"></div>',
            "html.parser",
        )
        self.assertEqual(_wechat_account(page), "固始发布")

    def test_extracts_account_name_from_dom(self):
        page = BeautifulSoup(
            '<strong id="js_name"> 固始县融媒体中心 </strong>',
            "html.parser",
        )
        self.assertEqual(_wechat_account(page), "固始县融媒体中心")

    def test_rejects_platform_names(self):
        page = BeautifulSoup(
            '<meta property="og:site_name" content="微信公众平台">'
            '<meta property="og:article:author" content="腾讯网">',
            "html.parser",
        )
        self.assertEqual(_wechat_account(page), "")

    def test_extracts_published_date_from_meta_and_page(self):
        meta_page = BeautifulSoup(
            '<meta property="article:published_time" content="2026-12-25T08:00:00+08:00">',
            "html.parser",
        )
        self.assertEqual(_published_date(meta_page), "2026-12-25")

        dom_page = BeautifulSoup('<span id="publish_time">2026年12月24日</span>', "html.parser")
        self.assertEqual(_published_date(dom_page), "2026-12-24")


if __name__ == "__main__":
    unittest.main()
