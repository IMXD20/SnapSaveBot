"""Route post URLs to their media providers."""
import re
from urllib.parse import urlsplit
from .snapinsta import get_media_data as _snapinsta
from .tiktok import get_media_data as _tiktok
from .x import POST_HOST, get_media_data as _x

async def get_media_data(url: str) -> dict:
    host = (urlsplit(url).hostname or "").lower()
    if re.fullmatch(POST_HOST, host): return await _x(url)
    if host == "tiktok.com" or host.endswith(".tiktok.com"): return await _tiktok(url)
    if host == "instagram.com" or host.endswith(".instagram.com"): return await _snapinsta(url)
    return {"error": "❌ Unsupported post URL."}
