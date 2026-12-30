import json
import unittest
from unittest.mock import AsyncMock, patch

import extractors.instagram as instagram

URL = "https://www.instagram.com/p/DhiO7k5gNgD/"


def embed_html(media: dict) -> str:
    context = {"gql_data": {"shortcode_media": media}}
    payload = json.dumps(json.dumps(context))[1:-1]
    return f'<script>"contextJSON":"{payload}"</script>'


class InstagramParseTests(unittest.TestCase):
    def test_video_embed(self):
        media = {
            "is_video": True,
            "video_url": "https://cdn.example/video.mp4",
            "display_url": "https://cdn.example/thumb.jpg",
            "edge_media_to_caption": {
                "edges": [{"node": {"text": "line one\nline two\nline three"}}]
            },
        }
        result = instagram.parse_embed(embed_html(media))
        self.assertEqual(result[0]["type"], "video")
        self.assertEqual(result[0]["url"], "https://cdn.example/video.mp4")
        self.assertEqual(result[0]["thumbnail"], "https://cdn.example/thumb.jpg")
        self.assertEqual(result[0]["caption"], "line one\nline two…")

    def test_carousel_embed(self):
        media = {
            "is_video": False,
            "edge_sidecar_to_children": {
                "edges": [
                    {"node": {"is_video": False, "display_url": "https://cdn.example/1.jpg"}},
                    {
                        "node": {
                            "is_video": True,
                            "video_url": "https://cdn.example/v.mp4",
                            "display_url": "https://cdn.example/t.jpg",
                        }
                    },
                ]
            },
            "edge_media_to_caption": {"edges": [{"node": {"text": "caption"}}]},
        }
        result = instagram.parse_embed(embed_html(media))
        self.assertEqual([item["type"] for item in result], ["image", "video"])
        self.assertEqual(result[0]["url"], "https://cdn.example/1.jpg")
        self.assertEqual(result[1]["url"], "https://cdn.example/v.mp4")
        self.assertEqual(result[0]["caption"], "caption")


class InstagramWorkflowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        instagram._blocked_until = 0.0

    async def test_uses_instagram_first(self):
        direct = [{"type": "video", "url": "https://cdn.example/v.mp4"}]
        snapsave = AsyncMock()
        with patch.object(instagram, "_fetch_instagram", AsyncMock(return_value=direct)), \
             patch.object(instagram, "_snapsave", snapsave), \
             patch.object(instagram.time, "monotonic", return_value=1000.0):
            result = await instagram.get_media_data(URL)
        self.assertEqual(result, {"results": direct})
        snapsave.assert_not_awaited()

    async def test_failure_uses_snapsave_and_blocks_instagram_for_three_hours(self):
        direct = [{"type": "video", "url": "https://cdn.example/v.mp4"}]
        fallback = {"results": [{"type": "image", "url": "https://cdn.example/1.jpg"}]}
        fetch = AsyncMock(side_effect=[RuntimeError("blocked"), direct])
        snapsave = AsyncMock(return_value=fallback)
        with patch.object(instagram, "_fetch_instagram", fetch), \
             patch.object(instagram, "_snapsave", snapsave):
            with patch.object(instagram.time, "monotonic", return_value=1000.0):
                first = await instagram.get_media_data(URL)
            with patch.object(instagram.time, "monotonic", return_value=1000.0 + 3 * 3600 - 1):
                second = await instagram.get_media_data(URL)
            with patch.object(instagram.time, "monotonic", return_value=1000.0 + 3 * 3600 + 1):
                third = await instagram.get_media_data(URL)
        self.assertEqual(first, fallback)
        self.assertEqual(second, fallback)
        self.assertEqual(third, {"results": direct})
        self.assertEqual(fetch.await_count, 2)
        self.assertEqual(snapsave.await_count, 2)

    async def test_usable_error_when_both_providers_fail(self):
        fetch = AsyncMock(side_effect=RuntimeError("HTTP 429 from embed"))
        snapsave = AsyncMock(return_value={"error": "❌ SnapSave found no media"})
        with patch.object(instagram, "_fetch_instagram", fetch), \
             patch.object(instagram, "_snapsave", snapsave), \
             patch.object(instagram.time, "monotonic", return_value=1000.0):
            result = await instagram.get_media_data(URL)
        self.assertIn("Instagram direct failed", result["error"])
        self.assertIn("HTTP 429 from embed", result["error"])
        self.assertIn("SnapSave found no media", result["error"])

    async def test_usable_error_when_embed_has_no_media(self):
        fetch = AsyncMock(return_value=None)
        snapsave = AsyncMock(return_value={"error": "❌ SnapSave error: timeout"})
        with patch.object(instagram, "_fetch_instagram", fetch), \
             patch.object(instagram, "_snapsave", snapsave), \
             patch.object(instagram.time, "monotonic", return_value=1000.0):
            result = await instagram.get_media_data(URL)
        self.assertIn("No media found in Instagram embed page", result["error"])
        self.assertIn("SnapSave error: timeout", result["error"])
