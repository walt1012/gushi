"""Regression tests for the weekly cover refresh script."""

import importlib.util
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "update_covers.py"
SPEC = importlib.util.spec_from_file_location("update_covers", SCRIPT)
update_covers = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(update_covers)


class UpdateCoversTests(unittest.TestCase):
    def setup_assets(self, directory: Path):
        assets = directory / "assets"
        covers = assets / "covers"
        covers.mkdir(parents=True)
        (covers / "keep.jpg").write_bytes(b"keep")
        (covers / "old.jpg").write_bytes(b"old")
        catalog = {
            "rotation": [{"file": "covers/keep.jpg", "title": "Keep"}],
            "weekly_photos": [
                {"file": "covers/old.jpg", "title": "Old"},
            ],
        }
        covers_json = assets / "covers.json"
        covers_json.write_text(json.dumps(catalog), encoding="utf-8")
        return assets, covers, covers_json, catalog

    @patch.object(update_covers.requests, "get")
    def test_commons_search_does_not_use_unsupported_sort_param(self, get):
        get.return_value.raise_for_status.return_value = None
        get.return_value.json.return_value = {
            "query": {"search": [{"title": "File:Gushi.jpg", "pageid": 1}]}
        }

        results = update_covers.search_commons("固始")

        self.assertEqual(results, [{"title": "File:Gushi.jpg", "pageid": 1}])
        self.assertNotIn("srsort", get.call_args.kwargs["params"])

    def test_failed_refresh_leaves_existing_files_and_catalog_untouched(self):
        with TemporaryDirectory() as directory:
            assets, covers, covers_json, catalog = self.setup_assets(Path(directory))
            with (
                patch.object(update_covers, "ASSETS_DIR", assets),
                patch.object(update_covers, "COVERS_DIR", covers),
                patch.object(update_covers, "COVERS_JSON", covers_json),
                patch.object(
                    update_covers,
                    "search_commons",
                    return_value=[{"title": "New.jpg", "pageid": 7}],
                ),
                patch.object(update_covers, "search_openverse", return_value=[]),
                patch.object(update_covers, "get_image_info", return_value=None),
            ):
                update_covers.main()

            self.assertTrue((covers / "keep.jpg").is_file())
            self.assertTrue((covers / "old.jpg").is_file())
            self.assertEqual(json.loads(covers_json.read_text(encoding="utf-8")), catalog)

    def test_successful_refresh_keeps_rotation_and_replaces_weekly_files(self):
        info = {
            "pageid": 7,
            "imageinfo": [
                {"thumburl": "https://example.org/thumb.jpg", "url": "https://example.org/a.jpg"}
            ],
            "extmetadata": {
                "LicenseUrl": {"value": "https://creativecommons.org/licenses/by-sa/4.0/"},
                "LicenseShortName": {"value": "CC BY-SA 4.0"},
                "ImageDescription": {"value": "A photo"},
                "Artist": {"value": "Someone"},
            },
        }

        def fake_download(url, dest):
            dest.write_bytes(b"new")
            return True

        with TemporaryDirectory() as directory:
            assets, covers, covers_json, _ = self.setup_assets(Path(directory))
            with (
                patch.object(update_covers, "ASSETS_DIR", assets),
                patch.object(update_covers, "COVERS_DIR", covers),
                patch.object(update_covers, "COVERS_JSON", covers_json),
                patch.object(
                    update_covers,
                    "search_commons",
                    return_value=[{"title": "New.jpg", "pageid": 7}],
                ),
                patch.object(update_covers, "search_openverse", return_value=[]),
                patch.object(update_covers, "get_image_info", return_value=info),
                patch.object(update_covers, "download_image", side_effect=fake_download),
            ):
                update_covers.main()

            self.assertTrue((covers / "keep.jpg").is_file())
            self.assertFalse((covers / "old.jpg").exists())
            self.assertTrue((covers / "commons-7.jpg").is_file())
            catalog = json.loads(covers_json.read_text(encoding="utf-8"))
            self.assertNotIn("weeks", catalog)
            self.assertEqual(catalog["rotation"][0]["file"], "covers/keep.jpg")
            photo = catalog["weekly_photos"][0]
            self.assertIn("commons.wikimedia.org/wiki/File:New.jpg", photo["source_url"])
            self.assertEqual(
                photo["license_url"], "https://creativecommons.org/licenses/by-sa/4.0/"
            )

    def test_openverse_candidates_are_used_and_metadata_is_kept(self):
        openverse = [
            {
                "id": "ov-123",
                "title": "Gushi street",
                "url": "https://example.org/ov.jpg",
                "foreign_landing_url": "https://example.org/photo/ov-123",
                "creator": "Someone",
                "created_on": "2025-01-02T00:00:00Z",
                "license": "by-sa",
                "license_version": "4.0",
                "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
            }
        ]

        def fake_download(url, dest):
            dest.write_bytes(b"new")
            return True

        with TemporaryDirectory() as directory:
            assets, covers, covers_json, _ = self.setup_assets(Path(directory))
            with (
                patch.object(update_covers, "ASSETS_DIR", assets),
                patch.object(update_covers, "COVERS_DIR", covers),
                patch.object(update_covers, "COVERS_JSON", covers_json),
                patch.object(update_covers, "search_commons", return_value=[]),
                patch.object(update_covers, "search_openverse", return_value=openverse),
                patch.object(update_covers, "download_image", side_effect=fake_download),
            ):
                update_covers.main()

            catalog = json.loads(covers_json.read_text(encoding="utf-8"))
            photo = catalog["weekly_photos"][0]
            self.assertEqual(photo["file"], "covers/openverse-ov-123.jpg")
            self.assertEqual(photo["artist"], "Someone")
            self.assertEqual(photo["year"], "2025")
            self.assertEqual(
                photo["license_url"], "https://creativecommons.org/licenses/by-sa/4.0/"
            )
            self.assertTrue((covers / "openverse-ov-123.jpg").is_file())


if __name__ == "__main__":
    unittest.main()
