import json
import unittest
from unittest.mock import AsyncMock, patch
import httpx
from extractors.tiktok import get_media_data, parse_photos

class TikTokTests(unittest.IsolatedAsyncioTestCase):
    def test_direct_page_photos(self):
        state = {"item": {"desc": "caption", "imagePost": {"images": [{"imageURL": {"urlList": ["https://example.com/a"]}}]}}}
        html = '<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__">' + json.dumps(state) + '</script>'
        result = parse_photos(html)
        self.assertEqual(result['results'][0]['url'], 'https://example.com/a')
        self.assertEqual(result['results'][0]['caption'], 'caption')

    async def test_fallback_prioritizes_photos_over_audio(self):
        request = httpx.Request('GET', 'https://example.com')
        responses = [httpx.Response(200, text='<html></html>', request=request), httpx.Response(200, json={'code': 0, 'data': {'images': ['https://example.com/a', 'https://example.com/b'], 'play': 'https://example.com/audio', 'title': 'caption'}}, request=request)]
        with patch('httpx.AsyncClient.get', new=AsyncMock(side_effect=responses)):
            result = await get_media_data('https://www.tiktok.com/@u/photo/123')
        self.assertEqual([item['type'] for item in result['results']], ['image', 'image'])
        self.assertEqual(result['results'][0]['caption'], 'caption')
