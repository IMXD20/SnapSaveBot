"""Route post URLs to their media providers."""
import re
from urllib.parse import urlsplit
from .instagram import get_media_data as _instagram
from .tiktok import get_media_data as _tiktok
from .x import POST_HOST, get_media_data as _x

async def get_media_data(url: str) -> dict:
    host = (urlsplit(url).hostname or "").lower()
    if re.fullmatch(POST_HOST, host): return await _x(url)
    if host == "tiktok.com" or host.endswith(".tiktok.com"): return await _tiktok(url)
    if host == "instagram.com" or host.endswith(".instagram.com"): return await _instagram(url)
    return {"error": "❌ Unsupported post URL."}
