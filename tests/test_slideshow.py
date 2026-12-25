import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

with patch.dict(os.environ, {
    "TELEGRAM_API_ID": "12345",
    "TELEGRAM_API_HASH": "test-api-hash",
    "TELEGRAM_BOT_TOKEN": "12345:test-token",
}):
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
        http.post.return_value = Response({"ok": True})
        context = AsyncMock()
        context.__aenter__.return_value = http
        peer = main.raw.types.InputPeerUser(user_id=123, access_hash=456)
        with patch.object(main.httpx, "AsyncClient", return_value=context), \
             patch.object(main, "url_to_disk_file", side_effect=download), \
             patch.object(main.app, "resolve_peer", new=AsyncMock(return_value=peer)) as resolve, \
             patch.object(main.app, "save_file", new=AsyncMock(return_value=object())), \
             patch.object(main.app, "invoke", new=AsyncMock(return_value=SimpleNamespace(photo=object()))) as invoke, \
             patch.object(main.Photo, "_parse", side_effect=[
                 SimpleNamespace(sizes=[SimpleNamespace(file_id="one")]),
                 SimpleNamespace(sizes=[SimpleNamespace(file_id="two")]),
             ]):
            await main.edit_inline_slideshow("inline-id", [
                {"type": "image", "url": "first"},
                {"type": "image", "url": "second"},
            ], "caption", "https://example.com", 123)

        payload = http.post.await_args_list[-1].kwargs["json"]
        self.assertEqual(payload["inline_message_id"], "inline-id")
        slideshow = payload["rich_message"]["blocks"][0]
        self.assertEqual([b["photo"]["media"] for b in slideshow["blocks"]], ["one", "two"])
        self.assertEqual(invoke.await_count, 2)
        resolve.assert_awaited_once_with(123)
        self.assertIs(invoke.await_args_list[0].args[0].peer, peer)
        self.assertEqual(http.post.await_count, 1)
        self.assertTrue(all(not os.path.exists(path) for path in files))
