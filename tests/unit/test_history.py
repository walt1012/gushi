"""Tests for selecting and displaying history events."""

import unittest
from datetime import date
from unittest.mock import Mock, patch

from gushi.render import browser_history, render_history
from gushi.services.search import on_this_day
from gushi.services.search.on_this_day import OnThisDayEvent, on_this_day_event

DAY = date(2026, 12, 16)


class OnThisDayEventTests(unittest.TestCase):
    def test_history_uses_llm_selection_from_candidates(self):
        candidates = [
            (1978, "中美两国政府发表建交公报"),
            (2001, "中国正式加入世界贸易组织"),
        ]
        search = Mock()
        search.query.return_value = [{"year": 2001, "event": "中国正式加入世界贸易组织"}]

        with patch.object(on_this_day, "_fetch_history_candidates", return_value=candidates):
            history = on_this_day_event(DAY, search)

        self.assertEqual(history, OnThisDayEvent(2001, "中国正式加入世界贸易组织"))
        self.assertEqual(search.query.call_count, 1)

    def test_history_falls_back_to_candidates_when_llm_invents_an_event(self):
        candidates = [
            (1978, "中美两国政府发表建交公报"),
            (2001, "中国正式加入世界贸易组织"),
        ]
        search = Mock()
        search.query.return_value = [{"year": 1900, "event": "编造事件"}]

        with patch.object(on_this_day, "_fetch_history_candidates", return_value=candidates):
            history = on_this_day_event(DAY, search)

        self.assertIn((history.year, history.description), set(candidates))

    def test_history_strips_notes_from_candidate_text(self):
        candidates = [(1893, "毛泽东诞辰（注：具体会晤日期需核实）")]
        search = Mock()
        search.query.return_value = [{"year": 1893, "event": "毛泽东诞辰"}]

        with patch.object(on_this_day, "_fetch_history_candidates", return_value=candidates):
            history = on_this_day_event(DAY, search)

        self.assertEqual(history.description, "毛泽东诞辰")
        self.assertNotIn("注：", history.description)

    def test_baidu_events_filter_the_requested_day(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "12": {
                "1216": [
                    {"year": "1978", "title": '<a href="#">中美两国政府发表建交公报</a>'},
                    {"year": "2027", "title": "未来事件"},
                ],
                "1217": [{"year": "2001", "title": "其他日期"}],
            }
        }

        with patch.object(on_this_day.requests, "get", return_value=response) as get:
            events = on_this_day._baidu_events(DAY)

        self.assertEqual(events, [(1978, "中美两国政府发表建交公报")])
        self.assertIn("eventsOnHistory/12.json", get.call_args.args[0])

    def test_wiki_events_parse_current_day(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "events": [
                {"year": 1978, "text": "中美两国政府发表建交公报"},
                {"year": 2001, "text": "中国加入世贸组织"},
            ]
        }

        with patch.object(on_this_day.requests, "get", return_value=response) as get:
            events = on_this_day._wiki_events(DAY)

        self.assertEqual(len(events), 2)
        self.assertIn("/12/16", get.call_args.args[0])

    def test_history_rendering_omits_sources_and_links(self):
        event = OnThisDayEvent(1978, "中美两国政府发表建交公报")

        for html in (render_history(DAY, event), browser_history(DAY, event)):
            self.assertIn("1978年12月16日", html)
            self.assertIn(event.description, html)
            self.assertNotIn("资料 ·", html)
            self.assertNotIn("<a ", html)


if __name__ == "__main__":
    unittest.main()
