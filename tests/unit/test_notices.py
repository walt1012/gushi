"""Tests for notice confirmation logic."""

import unittest
from datetime import datetime

from gushi.infra.config import CHINA
from gushi.models.notices import confirmed_notices


class ConfirmedNoticesTests(unittest.TestCase):
    def test_malformed_row_reports_problem_instead_of_raising(self):
        rows = [
            {
                "category": "sale",
                "title": "Notice",
                "source": "Official",
                "text": "Body",
                "url": "https://example.org/a",
                "posted_on": "2026-12-16",
                "paragraphs": "not-a-list",
            }
        ]

        active, problems = confirmed_notices(rows, datetime(2026, 12, 16, 8, tzinfo=CHINA))

        self.assertEqual(active, [])
        self.assertEqual(len(problems), 1)
        self.assertIn("Submission 1", problems[0])


if __name__ == "__main__":
    unittest.main()
