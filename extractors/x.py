"""Extract public X posts through X's embed endpoint, with FxTwitter fallback."""

import logging
import math
import re
from urllib.parse import urlsplit

import httpx
from yt_dlp.jsinterp import js_number_to_string

from .utils import limit_caption

log = logging.getLogger("snapsave.extractors.x")

POST_HOST = r"(?:(?:www|mobile)\.)?(?:x\.com|twitter\.com)"
POST_PATH = r"/(?:[a-z0-9_]+/status|i/web/status)/([0-9]{1,20})"
POST_URL = rf"https?://{POST_HOST}{POST_PATH}(?=$|[/?#\s.,!;)\]])(?:[/?#][^\s]*)?"


def _cdn_url(value: str | None, host: str) -> str | None:
    if not isinstance(value, str):
        return None
    parsed = urlsplit(value)
    if parsed.scheme == "https" and parsed.netloc == host:
        return value
    return None


def _media_results(items: list, caption: str | None) -> list[dict]:
    results = []
    for item in items:
        kind = item.get("type")
        if kind == "photo":
            url = _cdn_url(item.get("media_url_https") or item.get("url"), "pbs.twimg.com")
            if url:
                results.append({"type": "image", "url": url})
        elif kind in ("video", "animated_gif", "gif"):
            variants = (item.get("video_info") or {}).get("variants") or []
            mp4s = [
                variant for variant in variants
                if variant.get("content_type") == "video/mp4"
                and _cdn_url(variant.get("url"), "video.twimg.com")
            ]
            best = max(mp4s, key=lambda variant: variant.get("bitrate") or 0, default=None)
            url = best["url"] if best else _cdn_url(item.get("url"), "video.twimg.com")
            if url:
                thumbnail = _cdn_url(item.get("media_url_https") or item.get("thumbnail_url"), "pbs.twimg.com")
                results.append({"type": "video", "url": url, "thumbnail": thumbnail})
    results.sort(key=lambda item: item["type"] != "video")
    if results:
        results[0]["caption"] = limit_caption(caption)
    return results


async def get_media_data(post_url: str) -> dict:
    parts = urlsplit(post_url)
    match = re.match(rf"{POST_PATH}(?=/|$)", parts.path, re.IGNORECASE)
    if not match or not re.fullmatch(POST_HOST, parts.netloc, re.IGNORECASE):
        return {"error": "❌ Send a public X post link."}

    post_id = match[1]
    token = js_number_to_string((int(post_id) / 1e15) * math.pi, 36).replace("0", "").replace(".", "")
    async with httpx.AsyncClient(timeout=10) as client:
        for endpoint, params in (
            ("https://cdn.syndication.twimg.com/tweet-result", {"id": post_id, "token": token}),
            (f"https://api.fxtwitter.com/status/{post_id}", None),
        ):
            try:
                response = await client.get(endpoint, params=params)
                response.raise_for_status()
                data = response.json()
                if params is None:
                    data = data.get("tweet") or {}
                    items = (data.get("media") or {}).get("all") or []
                else:
                    items = data.get("mediaDetails") or []
                results = _media_results(items, data.get("text"))
                if results:
                    return {"results": results}
            except (httpx.HTTPError, ValueError, AttributeError, TypeError) as exc:
                log.warning("X provider %s failed (%s)", urlsplit(endpoint).hostname, type(exc).__name__)

    return {"error": "❌ Couldn't download media from this X post. Check that it's public and contains a photo or video."}
