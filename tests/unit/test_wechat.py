"""Tests for the WeChat proxy client."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from gushi.infra.utils.wechat import WeChatProxyClient


class WeChatProxyClientTests(unittest.TestCase):
    @patch("gushi.infra.utils.wechat.requests.post")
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

    @patch("gushi.infra.utils.wechat.requests.post")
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

    @patch("gushi.infra.utils.wechat.requests.post")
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


if __name__ == "__main__":
    unittest.main()
