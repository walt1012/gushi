"""Tests for HTTP total timeouts."""

import time
import unittest
from unittest.mock import Mock

from gushi.infra.utils import RequestTimeout, site_name
from gushi.infra.utils.httptimeout import post_with_timeout


class SiteNameTests(unittest.TestCase):
    def test_maps_known_hosts_to_chinese_names(self):
        self.assertEqual(site_name("m.yupao.com"), "鱼泡网")
        self.assertEqual(site_name("lysjlq.zfcg.henan.gov.cn"), "河南政府采购网")

    def test_falls_back_to_host_for_unknown_domains(self):
        self.assertEqual(site_name("example.org"), "example.org")


class HttpTimeoutTests(unittest.TestCase):
    def test_total_limit_is_used_as_socket_read_timeout(self):
        response = Mock()
        response.status_code = 200

        def chunks(chunk_size):
            yield b"a"
            time.sleep(0.05)
            yield b"b"

        response.iter_content.side_effect = chunks
        session = Mock()
        session.post.return_value = response

        with self.assertRaises(RequestTimeout):
            post_with_timeout(
                session,
                "https://example.org",
                json={},
                max_total=0.01,
                connect_timeout=1,
            )

        self.assertEqual(session.post.call_args.kwargs["timeout"], (1, 0.01))
        response.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
