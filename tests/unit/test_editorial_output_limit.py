import json
import unittest
from datetime import date
from unittest.mock import Mock, patch

from gushi.infra.providers import GEMINI_ENDPOINT, KILO_ENDPOINT, OPENROUTER_ENDPOINT
from gushi.services.editorial import prepare_drafts


def empty_reply():
    response = Mock(status_code=200, headers={})
    response.raise_for_status.return_value = None
    response.json.return_value = {"choices": [{"message": {"content": json.dumps({"items": []})}}]}
    return response


class EditorialOutputLimitTests(unittest.TestCase):
    @patch.dict("os.environ", {"EDITORIAL_PROVIDER_ORDER": ""})
    @patch("gushi.infra.providers.base.post_with_timeout", return_value=empty_reply())
    def test_all_editorial_providers_receive_the_raised_output_cap(self, post):
        lead = {
            "title": "Local story",
            "published_on": "2026-12-19",
            "source": "Example",
            "text": "Verified source text about a local story.",
        }

        with self.assertRaises(RuntimeError):
            prepare_drafts(
                [lead],
                [],
                date(2026, 12, 20),
                [0],
                gemini_key="gemini-key",
                openrouter_key="openrouter-key",
                kilo_key="kilo-key",
            )

        requests = [
            (call.args[1], call.kwargs["json"]["max_tokens"]) for call in post.call_args_list
        ]
        self.assertEqual(
            requests,
            [
                (GEMINI_ENDPOINT, 40000),
                (OPENROUTER_ENDPOINT, 40000),
                (KILO_ENDPOINT, 40000),
            ],
        )
        payloads = {call.args[1]: call.kwargs["json"] for call in post.call_args_list}
        self.assertIn("response_format", payloads[GEMINI_ENDPOINT])
        self.assertNotIn("response_format", payloads[OPENROUTER_ENDPOINT])
        self.assertNotIn("response_format", payloads[KILO_ENDPOINT])


if __name__ == "__main__":
    unittest.main()
