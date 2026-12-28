"""Tests for normalization merge behavior."""

import unittest
from unittest.mock import patch

from gushi.services.normalize import _enrich_lead, _merge_results


class NormalizeMergeTests(unittest.TestCase):
    def test_normalized_short_text_and_missing_fields_restored(self):
        lead = {
            "url": "https://example.org/news?id=1",
            "title": "原标题",
            "text": "完整的文章正文。" * 20,
            "channel": "wechat",
            "host": "example.org",
            "detail": "article_read",
            "source": "Example",
            "feed": "搜索 wechat",
            "published_on": "2026-12-20",
        }
        normalized = [
            {
                "url": "https://www.example.org/news?id=1&utm_source=share",
                "title": "新标题",
                "text": "摘要",
                "published_on": "",
            }
        ]

        merged = _merge_results(normalized, [lead])

        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["text"], lead["text"])
        self.assertEqual(merged[0]["channel"], "wechat")
        self.assertEqual(merged[0]["detail"], "article_read")

    def test_leads_omitted_by_model_are_kept(self):
        lead = {
            "url": "https://example.org/news?id=2",
            "title": "原标题",
            "text": "正文内容" * 10,
            "published_on": "2026-12-20",
            "source": "Example",
            "detail": "search_snippet",
        }
        merged = _merge_results([], [lead])
        self.assertEqual(merged, [lead])

    def test_incomplete_leads_are_dropped(self):
        lead = {
            "url": "https://example.org/news?id=4",
            "title": "原标题",
            "text": "正文内容" * 10,
        }
        merged = _merge_results([], [lead])
        self.assertEqual(merged, [])

    def test_model_invented_urls_are_dropped(self):
        lead = {
            "url": "https://example.org/news?id=3",
            "title": "原标题",
            "text": "正文内容" * 10,
            "published_on": "2026-12-20",
            "source": "Example",
            "detail": "search_snippet",
        }
        normalized = [
            {"url": "https://example.org/news?id=3", "title": "标题", "text": "摘要"},
            {"url": "https://example.org/fabricated", "title": "编造", "text": "编造内容"},
        ]
        merged = _merge_results(normalized, [lead])
        self.assertEqual([row["url"] for row in merged], [lead["url"]])

    def test_platform_sources_use_host_mapping(self):
        for url, raw, expected in (
            ("https://weibo.com/status/1", "微博平台", "微博"),
            ("https://www.douyin.com/video/2", "抖音-记录美好生活", "抖音"),
        ):
            lead = {
                "url": url,
                "title": "标题",
                "text": "正文内容" * 10,
                "published_on": "2026-12-20",
            }
            merged = _merge_results(
                [{"url": url, "title": "标题", "text": "正文", "source": raw}],
                [lead],
            )
            self.assertEqual(merged[0]["source"], expected)
            self.assertEqual(merged[0]["channel"], "web" if "weibo" in url else "douyin")

    def test_missing_standard_fields_are_filled(self):
        lead = {
            "url": "https://mp.weixin.qq.com/s/abc",
            "title": "标题",
            "text": "正文",
            "published_on": "2026-12-20",
            "source": "测试公众号",
        }
        merged = _merge_results(
            [{"url": lead["url"], "title": "标题", "text": "正文", "source": lead["source"]}],
            [lead],
        )
        self.assertEqual(merged[0]["channel"], "wechat")
        self.assertEqual(merged[0]["host"], "mp.weixin.qq.com")
        self.assertEqual(merged[0]["detail"], "search_snippet")

    @patch("gushi.services.normalize.article_page")
    def test_enrich_lead_keeps_search_snippet_and_fills_metadata(self, article_page):
        article_page.return_value = (
            "这是抓取到的完整文章正文。" * 100,
            {"published_on": "2026-12-20", "site": "Example"},
        )
        lead = {
            "url": "https://example.org/news",
            "title": "标题",
            "text": "搜索摘要",
            "source": "Example",
        }

        enriched = _enrich_lead(lead)

        self.assertEqual(enriched["text"], "搜索摘要")
        self.assertEqual(enriched["published_on"], "2026-12-20")


if __name__ == "__main__":
    unittest.main()
