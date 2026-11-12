import os

import httpx

from .utils import _req

API_ENDPOINT = "https://api.onegrab.fun/api/snap"
API_KEY = os.getenv("ONEGRAB_API_KEY", "LAWDELASSAN")

# Telegram caption hard limit is 1024 characters.
MAX_CAPTION_LEN = 1000


def _clean_caption(title) -> str | None:
    """Title doubles as the caption; keep it within Telegram's limit."""
    if not isinstance(title, str):
        return None
    text = title.strip()
    if not text:
        return None
    return text[:MAX_CAPTION_LEN]


async def get_media_data(post_url: str) -> dict:
    """
    Extract TikTok / Instagram media through the onegrab API.

    API shape:
        video post     -> {"videos": [{"url", "thumbnail"?}], "audios": [...], "title": str}
        image carousel -> {"images": ["url", ...], "title": str}

    The "audios" track is intentionally ignored — no separate audio is delivered.

    Returns {"results": [...]} on success, {"error": "..."} on failure.
    Each result: {"type": "video"|"image", "url", "caption", "thumbnail"}.
    """
    params = {"api_key": API_KEY, "url": post_url}

    try:
        async with httpx.AsyncClient() as client:
            resp = await _req(
                client, "GET", API_ENDPOINT, params=params, timeout=60
            )
    except httpx.HTTPError as e:
        return {"error": f"❌ Network error: {str(e)[:100]}"}

    try:
        data = resp.json()
    except ValueError:
        return {"error": "❌ Downloader returned an invalid response"}

    if not isinstance(data, dict):
        return {"error": "❌ Downloader returned an unexpected payload"}

    if data.get("error"):
        return {"error": f"❌ {str(data['error'])[:150]}"}

    caption = _clean_caption(data.get("title"))
    videos = data.get("videos") or []
    images = data.get("images") or []

    # TikTok albums expose the background track as both audios[0] and videos[0]
    # (byte-identical URL). Drop any video that is really the audio track.
    audio_urls = {
        item.get("url") if isinstance(item, dict) else item
        for item in (data.get("audios") or [])
    }
    audio_urls.discard(None)

    results: list[dict] = []

    # Videos first: a mixed post should lead with the playable media.
    for item in videos:
        url = item.get("url") if isinstance(item, dict) else item
        if not url or url in audio_urls:
            continue
        results.append(
            {
                "type": "video",
                "url": url,
                "caption": None,
                "thumbnail": (
                    item.get("thumbnail") if isinstance(item, dict) else None
                ),
            }
        )

    for item in images:
        url = item.get("url") if isinstance(item, dict) else item
        if not url:
            continue
        results.append(
            {"type": "image", "url": url, "caption": None, "thumbnail": url}
        )

    if not results:
        return {"error": "❌ No media found in the post"}

    # Albums: caption on the first item only is enough for Telegram.
    results[0]["caption"] = caption

    return {"results": results}
