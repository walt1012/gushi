"""Tests for structured event logging."""

import logging
import unittest

from gushi.utils.logging import _format_value, log_event


class LogFormatTests(unittest.TestCase):
    def test_scalars_and_quoted_values(self):
        self.assertEqual(_format_value(True), "true")
        self.assertEqual(_format_value(3), "3")
        self.assertEqual(_format_value(1.234), "1.234")
        self.assertEqual(_format_value("search"), "search")
        self.assertEqual(_format_value("two words"), '"two words"')
        self.assertEqual(_format_value("a|b"), '"a|b"')
        self.assertEqual(_format_value({"Kilo": 1}), '{"Kilo":1}')
        self.assertEqual(_format_value({"Kilo": "a b"}), '"{\\"Kilo\\":\\"a b\\"}"')

    def test_event_formats_fields_and_skips_none(self):
        logger = logging.getLogger("gushi.test_logging")
        with self.assertLogs(logger, level="INFO") as captured:
            log_event(logger, logging.INFO, "phase.finish", stage="search", detail=None, leads=5)
        self.assertIn("event=phase.finish stage=search leads=5", captured.output[0])
        self.assertNotIn("detail=", captured.output[0])


if __name__ == "__main__":
    unittest.main()
