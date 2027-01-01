"""Tests for centralized configuration validation."""

import unittest
from unittest.mock import patch

from gushi.infra import config


class ConfigValidationTests(unittest.TestCase):
    def test_static_config_is_valid(self):
        config.validate_config()

    def test_inverted_range_raises(self):
        with patch.object(config, "EVIDENCE_LEN_MIN", 100):
            with self.assertRaises(ValueError):
                config.validate_config()

    def test_non_positive_timeout_raises(self):
        with patch.object(config, "SEARCH_MAX_TOTAL_SECONDS", 0):
            with self.assertRaises(ValueError):
                config.validate_config()


if __name__ == "__main__":
    unittest.main()
