import unittest
from datetime import date
from unittest.mock import patch

from gushi.infra.providers import GEMINI_ENDPOINT, KILO_ENDPOINT, OPENROUTER_ENDPOINT
from gushi.services.editorial import prepare_drafts


class EditorialOutputLimitTests(unittest.TestCase):
    @patch.dict(
        "os.environ",
        {
            "EDITORIAL_PROVIDER_ORDER": "",
            "KILO_MODELS": "kilo-test",
            "GEMINI_MODELS": "gemini-test",
            "OPENROUTER_MODELS": "openrouter-test",
        },
    )
    @patch(
        "gushi.services.editorial_client.drafts_from_chat",
        return_value=({}, "No drafts passed the source excerpt check"),
    )
    def test_all_editorial_providers_receive_the_raised_output_cap(self, drafts_from_chat):
        lead = {
            "title": "Local story",
            "published_on": "2026-12-19",
            "source": "Example",
            "text": "Verified source text about a local story.",
        }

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
            (call.kwargs["provider"], call.args[1], call.args[3]["max_tokens"])
            for call in drafts_from_chat.call_args_list
        ]
        self.assertEqual(
            requests,
            [
                ("Kilo", KILO_ENDPOINT, 40000),
                ("Google AI Studio", GEMINI_ENDPOINT, 40000),
                ("OpenRouter", OPENROUTER_ENDPOINT, 40000),
            ],
        )


if __name__ == "__main__":
    unittest.main()
