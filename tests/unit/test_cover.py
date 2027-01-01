"""Tests for building a cover from selected story pages."""

import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bs4 import BeautifulSoup

from gushi.services import cover
from gushi.services.fetch import _page_images


class CoverTests(unittest.TestCase):
    def test_image_dimensions_parse_png_header(self):
        header = b"\x89PNG\r\n\x1a\n" + b"\x00" * 4 + b"IHDR"
        header += (1200).to_bytes(4, "big") + (800).to_bytes(4, "big")
        self.assertEqual(cover._image_dimensions(header), (1200, 800))

    def test_image_dimensions_parse_webp_vp8x_header(self):
        header = b"RIFF" + b"\x00" * 4 + b"WEBP" + b"VP8X" + b"\x00" * 4
        header += b"\x00"  # flags
        header += (1199).to_bytes(3, "little")  # width - 1
        header += (799).to_bytes(3, "little")  # height - 1
        header += b"\x00" * 4
        self.assertEqual(cover._image_dimensions(header), (1200, 800))

    def test_page_images_filters_placeholder_images(self):
        page = BeautifulSoup(
            '<html><head><meta property="og:image" content="https://example.org/og.jpg"></head>'
            '<body><img src="/logo.png" class="logo">'
            '<div class="swiper-container"><img src="/promo.jpg" width="800" height="600"></div>'
            '<img src="/static/assets/layout/nothing.png" width="800" height="600">'
            '<div id="js_content"><img src="/photo.jpg" width="800" height="600">'
            '<img src="/icon.png" class="icon"></div></body></html>',
            "html.parser",
        )

        self.assertEqual(
            _page_images(page, "https://example.org/story"),
            ["https://example.org/og.jpg", "https://example.org/photo.jpg"],
        )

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

            result = cover.build_cover(["https://example.org/story"], date(2026, 12, 29), dest_dir)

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
