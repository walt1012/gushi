"""Tests for normalization merge behavior."""

import unittest

from gushi.services.normalize import _merge_results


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
            "detail": "search_snippet",
        }
        merged = _merge_results([], [lead])
        self.assertEqual(merged, [lead])

    def test_missing_standard_fields_are_filled(self):
        merged = _merge_results(
            [{"url": "https://mp.weixin.qq.com/s/abc", "title": "标题", "text": "正文"}],
            [],
        )
        self.assertEqual(merged[0]["channel"], "wechat")
        self.assertEqual(merged[0]["host"], "mp.weixin.qq.com")
        self.assertEqual(merged[0]["detail"], "search_snippet")


if __name__ == "__main__":
    unittest.main()
