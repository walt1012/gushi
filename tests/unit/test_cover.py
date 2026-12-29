"""Tests for building a cover from selected story pages."""

import unittest
from datetime import date
from unittest.mock import patch

from gushi.services import cover


class CoverTests(unittest.TestCase):
    @patch("gushi.services.cover._download_cover")
    @patch("gushi.services.cover.article_page")
    def test_build_cover_uses_article_image(self, article_page, download_cover):
        article_page.return_value = (
            "",
            {"images": ["https://example.org/photo.jpg"]},
        )
        download_cover.return_value = cover.ASSETS_DIR / "covers" / "editorial-2026-12-29.jpg"

        result = cover.build_cover(["https://example.org/story"], date(2026, 12, 29))

        self.assertIsNotNone(result)
        self.assertEqual(result["file"], "covers/editorial-2026-12-29.jpg")
        self.assertEqual(result["source_url"], "https://example.org/story")
        article_page.assert_called_once_with("https://example.org/story")

    @patch("gushi.services.cover.article_page")
    def test_build_cover_returns_none_without_images(self, article_page):
        article_page.return_value = ("", {})

        self.assertIsNone(cover.build_cover(["https://example.org/story"], date(2026, 12, 29)))


if __name__ == "__main__":
    unittest.main()
