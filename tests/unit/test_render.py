"""Tests for cover selection."""

import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from gushi.infra import render


class CoverTests(unittest.TestCase):
    def test_missing_weekly_entry_falls_back_without_raising(self):
        photo = {"file": "covers/a.jpg", "title": "A"}
        catalog = {
            "rotation": [photo],
            "weekly_photos": [],
            "weeks": {"2026-01-01": ["covers/missing.jpg", "covers/a.jpg"]},
        }
        with TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "covers.json").write_text(json.dumps(catalog), encoding="utf-8")
            with patch.object(render, "ASSETS", path):
                cover = render.cover_for(date(2026, 1, 2))
        self.assertEqual(cover["file"], "covers/a.jpg")


if __name__ == "__main__":
    unittest.main()
