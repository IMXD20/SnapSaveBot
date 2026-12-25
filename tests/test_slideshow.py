import os
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import main


class Response:
    def __init__(self, value):
        self.value = value

    def json(self):
        return self.value


class SlideshowTests(unittest.IsolatedAsyncioTestCase):
    async def test_uploads_photos_and_edits_inline_message(self):
        files = []

        def download(url, extension):
            fd, path = tempfile.mkstemp(suffix=".jpg")
            os.close(fd)
            files.append(path)
            return path

        http = AsyncMock()
        http.post.side_effect = [
            Response({"ok": True, "result": {"photo": [{"file_id": "one"}], "message_id": 1}}),
            Response({"ok": True}),
            Response({"ok": True, "result": {"photo": [{"file_id": "two"}], "message_id": 2}}),
            Response({"ok": True}),
            Response({"ok": True}),
        ]
        context = AsyncMock()
        context.__aenter__.return_value = http
        with patch.dict(os.environ, {"TELEGRAM_STAGING_CHAT_ID": "123"}), \
             patch.object(main.httpx, "AsyncClient", return_value=context), \
             patch.object(main, "url_to_disk_file", side_effect=download):
            await main.edit_inline_slideshow("inline-id", [
                {"type": "image", "url": "first"},
                {"type": "image", "url": "second"},
            ], "caption", "https://example.com")

        payload = http.post.await_args_list[-1].kwargs["json"]
        self.assertEqual(payload["inline_message_id"], "inline-id")
        slideshow = payload["rich_message"]["blocks"][0]
        self.assertEqual([b["photo"]["media"] for b in slideshow["blocks"]], ["one", "two"])
        self.assertTrue(all(not os.path.exists(path) for path in files))

    async def test_missing_staging_chat_is_reported(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "TELEGRAM_STAGING_CHAT_ID"):
                await main.edit_inline_slideshow("id", [], "", "https://example.com")
