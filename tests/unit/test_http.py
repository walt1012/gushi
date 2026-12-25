"""Tests for activity-aware HTTP timeouts."""

import time
import unittest
from unittest.mock import Mock

from gushi.infra.utils import ActivityTimeout
from gushi.infra.utils.httptimeout import post_with_activity


class HttpTimeoutTests(unittest.TestCase):
    def test_idle_window_is_used_as_socket_read_timeout(self):
        response = Mock()
        response.status_code = 200

        def chunks(chunk_size):
            yield b"a"
            time.sleep(0.05)
            yield b"b"

        response.iter_content.side_effect = chunks
        session = Mock()
        session.post.return_value = response

        with self.assertRaises(ActivityTimeout):
            post_with_activity(
                session,
                "https://example.org",
                json={},
                max_total=2,
                idle_timeout=0.01,
                connect_timeout=1,
            )

        self.assertEqual(session.post.call_args.kwargs["timeout"], (1, 0.01))
        response.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
