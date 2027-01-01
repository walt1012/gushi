"""End-to-end pipeline output tests with mocked network phases."""

import json
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from gushi.config import CHINA
from gushi.pipeline import _editorial_summary, _write_outputs, build_edition
from gushi.services.editorial import EditorialAttempt, EditorialOutcome
from gushi.services.search.on_this_day import OnThisDayEvent
from gushi.services.sources import SourceCheck

DAY = datetime(2026, 12, 16, 7, 0, tzinfo=CHINA)
LEAD = {
    "title": "固始县总工会直播招聘",
    "url": "https://example.org/news/1",
    "published_on": "2026-12-15",
    "text": "固始县总工会举行线上招聘会，54家企业提供1365个岗位，求职者可以在直播间咨询工资、工作地点和招聘要求，活动将持续三天。",
    "host": "example.org",
    "source": "Example",
    "feed": "搜索 web",
    "channel": "web",
    "detail": "article_read",
}
DRAFT = {
    "headline": "县总工会举办线上招聘会",
    "paragraphs": ["固始县总工会举行线上招聘会，54家企业提供1365个岗位。"],
    "evidence": "54家企业提供1365个岗位",
    "provider": "Kilo",
    "model": "test-model",
}


class PipelineOutputTests(unittest.TestCase):
    def test_build_and_write_outputs_happy_path(self):
        with TemporaryDirectory() as directory:
            options = SimpleNamespace(out=Path(directory), story_history=None)
            with (
                patch("gushi.pipeline.load_sources", return_value=[]),
                patch(
                    "gushi.pipeline._run_search_phase",
                    return_value=(
                        [SourceCheck("Test feed", "Fetched · 1 links · 1 leads", 1, False)],
                        [LEAD],
                        OnThisDayEvent(1978, "中美两国政府发表建交公报"),
                        {("Kilo", "web"): {"calls": 1, "hits": 1, "errors": 0}},
                        0,
                    ),
                ),
                patch(
                    "gushi.pipeline.normalize_leads",
                    side_effect=lambda leads: (leads, "Kilo", ""),
                ),
                patch(
                    "gushi.pipeline.prepare_drafts",
                    return_value=EditorialOutcome({0: DRAFT}, "ok", []),
                ),
                patch("gushi.pipeline.build_cover", return_value=None),
            ):
                edition = build_edition(options, DAY)

            self.assertEqual([item.title for item in edition.items], [DRAFT["headline"]])
            self.assertFalse(edition.editorial_failed)

            _write_outputs(edition, DAY)

            out = options.out
            for name in ("preview.html", "wechat.html", "review.md", "candidates.json"):
                self.assertTrue((out / name).is_file(), name)
            self.assertTrue((out / "cover.jpg").is_file())
            edition_json = json.loads((out / "edition.json").read_text(encoding="utf-8"))
            self.assertEqual(edition_json["entries"], 1)
            self.assertIn("cover", edition_json)
            self.assertIn(DRAFT["headline"], (out / "preview.html").read_text(encoding="utf-8"))


class EditorialSummaryTests(unittest.TestCase):
    def test_summary_lists_provider_and_fallback_errors(self):
        drafts = {0: {"provider": "OpenRouter"}}
        attempts = [
            EditorialAttempt(
                "Google AI Studio", "gemini-3.8-flash", "HTTP 429 rate limited", drafted=False
            ),
            EditorialAttempt(
                "OpenRouter",
                "openrouter/free",
                "Drafted 1 stories with source excerpts for review · Model used test-model",
                drafted=True,
            ),
        ]

        self.assertEqual(
            _editorial_summary(drafts, attempts),
            "provider=OpenRouter(1) fallback_reason=Google AI Studio (HTTP 429 rate limited)",
        )


if __name__ == "__main__":
    unittest.main()
