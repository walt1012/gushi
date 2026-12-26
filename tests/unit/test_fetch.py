"""Tests for article fetching helpers."""

import unittest

from bs4 import BeautifulSoup

from gushi.services.fetch import _wechat_account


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


if __name__ == "__main__":
    unittest.main()
