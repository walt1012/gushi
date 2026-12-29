"""Tests for selecting and displaying history events."""

import unittest
from datetime import date
from unittest.mock import Mock

from gushi.infra.render import browser_history, render_history
from gushi.services.on_this_day import OnThisDayEvent, on_this_day_event

DAY = date(2026, 12, 16)


class OnThisDayEventTests(unittest.TestCase):
    def test_history_selects_one_event_from_a_batch_without_sources(self):
        events = [
            {"year": 1978, "event": "中美两国政府发表建交公报"},
            {"year": 2001, "event": "中国正式加入世界贸易组织"},
        ]
        search = Mock()
        search.query.return_value = events

        history = on_this_day_event(DAY, search)

        self.assertIn(
            (history.year, history.description),
            {(event["year"], event["event"]) for event in events},
        )
        self.assertEqual(search.query.call_count, 1)

    def test_history_strips_model_notes(self):
        search = Mock()
        search.query.return_value = [
            {
                "year": 1893,
                "event": "毛泽东诞辰（注：具体会晤日期需核实，常见12月26日大事件较少，以下为确凿事件）",
            }
        ]

        history = on_this_day_event(DAY, search)

        self.assertEqual(history.description, "毛泽东诞辰")
        self.assertNotIn("注：", history.description)

    def test_history_rendering_omits_sources_and_links(self):
        event = OnThisDayEvent(1978, "中美两国政府发表建交公报")

        for html in (render_history(DAY, event), browser_history(DAY, event)):
            self.assertIn("1978年12月16日", html)
            self.assertIn(event.description, html)
            self.assertNotIn("资料 ·", html)
            self.assertNotIn("<a ", html)


if __name__ == "__main__":
    unittest.main()
