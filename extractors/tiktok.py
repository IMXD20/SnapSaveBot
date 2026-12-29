import json
import re
import httpx
from .utils import limit_caption

_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"}

async def is_slideshow(post_url: str) -> bool:
    if "/photo/" in post_url: return True
    if "/video/" in post_url: return False
    try:
        async with httpx.AsyncClient(headers=_HEADERS, timeout=15, follow_redirects=True) as client:
            response = await client.get(post_url)
            return "/photo/" in str(response.url)
    except httpx.HTTPError:
        return False

def _find_posts(value):
    if isinstance(value, dict):
        if isinstance(value.get("imagePost"), dict): yield value
        for child in value.values(): yield from _find_posts(child)
    elif isinstance(value, list):
        for child in value: yield from _find_posts(child)

def parse_photos(html: str) -> dict:
    for match in re.finditer(r'<script\b[^>]*\bid=["\'](?:__UNIVERSAL_DATA_FOR_REHYDRATION__|SIGI_STATE)["\'][^>]*>(.*?)</script>', html, re.I | re.S):
        try: state = json.loads(match.group(1))
        except (ValueError, TypeError): continue
        for post in _find_posts(state):
            results = []
            for image in post["imagePost"].get("images", []):
                if not isinstance(image, dict): continue
                image_url = image.get("imageURL") or image.get("displayImage") or {}
                urls = image_url.get("urlList", []) if isinstance(image_url, dict) else []
                if urls and isinstance(urls[0], str):
                    results.append({"type": "image", "url": urls[0], "caption": None, "thumbnail": urls[0]})
            if results:
                results[0]["caption"] = limit_caption(post.get("desc"))
                return {"results": results}
    return {"error": "❌ Couldn't extract photos from this TikTok post. It may be unavailable or blocked."}

async def get_media_data(post_url: str) -> dict:
    async with httpx.AsyncClient(headers=_HEADERS, timeout=30, follow_redirects=True) as client:
        try:
            response = await client.get(post_url)
            response.raise_for_status()
            result = parse_photos(response.text)
            if "results" in result:
                return result
        except httpx.HTTPError:
            pass

        # TikTok often omits post data from its public HTML. TikWM is a
        # fallback for those responses, including short-link redirects.
        try:
            response = await client.get("https://www.tikwm.com/api/", params={"url": post_url})
            response.raise_for_status()
            payload = response.json()
            data = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(data, dict) or payload.get("code") != 0:
                raise ValueError("Invalid TikWM response")
            images = data.get("images") or []
            results = [
                {"type": "image", "url": url, "caption": None, "thumbnail": url}
                for url in images if isinstance(url, str) and url.startswith("https://")
            ] if isinstance(images, list) else []
            if not results and isinstance(data.get("play"), str) and data["play"].startswith("https://"):
                results = [{"type": "video", "url": data["play"], "caption": None, "thumbnail": data.get("cover")}]
            if results:
                results[0]["caption"] = limit_caption(data.get("title"))
                return {"results": results}
        except (httpx.HTTPError, ValueError, TypeError):
            pass
    return {"error": "❌ Couldn't extract media from this TikTok post. Please check that it is public."}
