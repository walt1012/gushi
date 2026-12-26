"""Tests for cover selection."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from gushi.infra import render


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
