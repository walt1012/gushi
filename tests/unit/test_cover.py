"""Tests for building a cover from selected story pages."""

import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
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

        def fake_download(image_url, dest):
            dest.write_bytes(b"image")
            return True

        download_cover.side_effect = fake_download
        with TemporaryDirectory() as directory:
            dest_dir = Path(directory)

            result = cover.build_cover(
                ["https://example.org/story"], date(2026, 12, 29), dest_dir
            )

            self.assertEqual(result["file"], "cover.jpg")
            self.assertEqual(result["source_url"], "https://example.org/story")
            self.assertTrue((dest_dir / "cover.jpg").is_file())
        article_page.assert_called_once_with("https://example.org/story")

    @patch("gushi.services.cover.article_page")
    def test_build_cover_returns_none_without_images(self, article_page):
        article_page.return_value = ("", {})
        with TemporaryDirectory() as directory:
            result = cover.build_cover(
                ["https://example.org/story"], date(2026, 12, 29), Path(directory)
            )

        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
