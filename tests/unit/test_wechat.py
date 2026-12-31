"""Tests for the WeChat proxy client."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from gushi.infra.utils.wechat_client import WeChatProxyClient, wake_proxy


class WeChatProxyClientTests(unittest.TestCase):
    @patch("gushi.infra.utils.wechat_client.requests.post")
    def test_upload_media_uses_authorization_header(self, post):
        response = Mock()
        response.json.return_value = {"media_id": "media-1"}
        post.return_value = response
        client = WeChatProxyClient("https://proxy.example", "secret-token")

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cover.jpg"
            path.write_bytes(b"jpg")
            media_id = client.upload_media(str(path))

        self.assertEqual(media_id, "media-1")
        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://proxy.example/media/upload")
        self.assertNotIn("secret-token", args[0])
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer secret-token")

    @patch("gushi.infra.utils.wechat_client.requests.post")
    def test_upload_media_rejects_wechat_error(self, post):
        response = Mock()
        response.json.return_value = {"errcode": 40001, "errmsg": "invalid credential"}
        post.return_value = response
        client = WeChatProxyClient("https://proxy.example", "secret-token")

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cover.jpg"
            path.write_bytes(b"jpg")
            with self.assertRaises(RuntimeError):
                client.upload_media(str(path))

    @patch("gushi.infra.utils.wechat_client.requests.post")
    def test_create_draft_sends_author_and_comment_fields(self, post):
        response = Mock()
        response.json.return_value = {"media_id": "draft-1"}
        post.return_value = response
        client = WeChatProxyClient("https://proxy.example", "secret-token")

        client.create_draft(
            "标题",
            "<p>正文</p>",
            cover_media_id="cover-1",
            author="walt1012",
            need_open_comment=True,
            only_fans_can_comment=False,
        )

        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["author"], "walt1012")
        self.assertEqual(payload["need_open_comment"], 1)
        self.assertEqual(payload["only_fans_can_comment"], 0)


class WakeProxyTests(unittest.TestCase):
    @patch("gushi.infra.utils.wechat_client.requests.get")
    def test_sends_health_request_in_daemon_thread(self, get):
        created = []

        def fake_thread(target, args=(), daemon=None):
            thread = Mock()
            thread.daemon = daemon
            created.append((thread, target, args))
            return thread

        with patch("gushi.infra.utils.wechat_client.threading.Thread", side_effect=fake_thread):
            wake_proxy("https://proxy.example/some/path")

        thread, target, args = created[0]
        self.assertTrue(thread.daemon)
        thread.start.assert_called_once()
        target(*args)
        self.assertEqual(get.call_args.args[0], "https://proxy.example/health")

    @patch("gushi.infra.utils.wechat_client.threading.Thread")
    def test_skips_missing_or_invalid_url(self, thread):
        with patch.dict("os.environ", {}, clear=True):
            wake_proxy()
        wake_proxy("not-a-url")
        thread.assert_not_called()


class WeChatDraftScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        script = Path(__file__).resolve().parents[2] / "scripts" / "wechat_draft.py"
        spec = importlib.util.spec_from_file_location("wechat_draft", script)
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)

    def edition(self, directory: str) -> Path:
        path = Path(directory) / "edition.json"
        path.write_text(
            json.dumps(
                {"title": "t", "content": "c", "entries": 1, "history": True, "cover": None}
            ),
            encoding="utf-8",
        )
        return path

    def make_client(self):
        client = Mock()
        client.health_check.return_value = True
        client.upload_media.return_value = "media-1"
        return client

    def test_does_not_retry_ambiguous_timeout(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.edition(directory)
            client = self.make_client()
            client.create_draft.side_effect = requests.ReadTimeout("timeout")
            with (
                patch.object(self.module, "WeChatProxyClient", return_value=client),
                patch.object(self.module.time, "sleep"),
                self.assertRaises(RuntimeError),
            ):
                self.module.create_draft(path, "https://proxy.example", "token")
        self.assertEqual(client.create_draft.call_count, 1)

    def test_retries_connect_timeout(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.edition(directory)
            client = self.make_client()
            client.create_draft.side_effect = [
                requests.ConnectTimeout("connect"),
                {"media_id": "draft-1"},
            ]
            with (
                patch.object(self.module, "WeChatProxyClient", return_value=client),
                patch.object(self.module.time, "sleep"),
            ):
                self.module.create_draft(path, "https://proxy.example", "token")
        self.assertEqual(client.create_draft.call_count, 2)


if __name__ == "__main__":
    unittest.main()
