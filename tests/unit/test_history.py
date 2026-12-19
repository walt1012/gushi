"""Tests for selecting and displaying history events."""

import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from gushi.on_this_day.history_today import (
    HistoryEvent,
    history_event_for,
    history_events_from_results,
)
from gushi.pipeline.redraft import replay
from gushi.render.layout import browser_history, render_history
from gushi.search import FallbackSearch, QUERIES

DAY = date(2026, 12, 16)


class HistoryEventTests(unittest.TestCase):
    def test_history_selects_one_event_from_a_batch_without_sources(self):
        events = [
            {"year": 1978, "event": "中美两国政府发表建交公报"},
            {"year": 2001, "event": "中国正式加入世界贸易组织"},
        ]
        search = Mock()
        search.query.return_value = events

        history = history_event_for(DAY, search)

        self.assertIn(
            (history.year, history.description),
            {(event["year"], event["event"]) for event in events},
        )
        self.assertEqual(search.query.call_count, len(QUERIES["history"]))

    def test_unusable_qianfan_hits_fall_back_to_groq_then_kilo(self):
        qianfan = Mock()
        qianfan.query.return_value = [
            {"title": "No matching event", "text": "No date or event found."}
        ]
        groq = Mock()
        groq.query.return_value = [
            {"year": 1978, "event": "中美两国政府发表建交公报"}
        ]
        kilo = Mock()

        def has_history_events(rows):
            return bool(history_events_from_results(rows, DAY))

        search = FallbackSearch(
            FallbackSearch(
                qianfan,
                groq,
                fallback_on_empty=True,
                accept_results=has_history_events,
            ),
            kilo,
            fallback_on_empty=True,
            accept_results=has_history_events,
        )

        history = history_event_for(DAY, search)

        self.assertEqual(history, HistoryEvent(1978, "中美两国政府发表建交公报"))
        qianfan.query.assert_called_once()
        groq.query.assert_called_once()
        kilo.query.assert_not_called()

    def test_valid_qianfan_hits_prevent_llm_fallback(self):
        qianfan = Mock()
        qianfan.query.return_value = [
            {
                "title": "历史上的今天",
                "text": "1978年12月16日，中美两国政府发表建交公报。",
            }
        ]
        groq = Mock()
        kilo = Mock()

        def has_history_events(rows):
            return bool(history_events_from_results(rows, DAY))

        search = FallbackSearch(
            FallbackSearch(
                qianfan,
                groq,
                fallback_on_empty=True,
                accept_results=has_history_events,
            ),
            kilo,
            fallback_on_empty=True,
            accept_results=has_history_events,
        )

        history = history_event_for(DAY, search)

        self.assertEqual(history, HistoryEvent(1978, "中美两国政府发表建交公报。"))
        groq.query.assert_not_called()
        kilo.query.assert_not_called()

    def test_history_rendering_omits_sources_and_links(self):
        event = HistoryEvent(1978, "中美两国政府发表建交公报")

        for html in (render_history(DAY, event), browser_history(DAY, event)):
            self.assertIn("1978年12月16日", html)
            self.assertIn(event.description, html)
            self.assertNotIn("资料 ·", html)
            self.assertNotIn("<a ", html)

    def test_redraft_restores_history_without_a_source_link(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "edition.json").write_text(
                json.dumps(
                    {
                        "date": DAY.isoformat(),
                        "demo": False,
                        "content": (
                            "<section class='history'><p><strong>1978年12月16日</strong>"
                            "，中美两国政府发表建交公报。</p></section>"
                        ),
                    }
                ),
                encoding="utf-8",
            )
            (path / "candidates.json").write_text("[]", encoding="utf-8")

            _, _, history = replay(path, DAY)

        self.assertEqual(history, HistoryEvent(1978, "中美两国政府发表建交公报。"))

    def test_redraft_restores_pre_common_era_history(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "edition.json").write_text(
                json.dumps(
                    {
                        "date": DAY.isoformat(),
                        "demo": False,
                        "content": (
                            "<section class='history'><p><strong>公元前44年12月16日</strong>"
                            "，凯撒在元老院遇刺。</p></section>"
                        ),
                    }
                ),
                encoding="utf-8",
            )
            (path / "candidates.json").write_text("[]", encoding="utf-8")

            _, _, history = replay(path, DAY)

        self.assertEqual(history, HistoryEvent(-44, "凯撒在元老院遇刺。"))


if __name__ == "__main__":
    unittest.main()
