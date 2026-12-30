"""Instagram media via Instagram's embed page, with SnapSave fallback.

After a direct Instagram failure, Instagram is skipped for three hours and
requests go straight to SnapSave.
"""

import json
import logging
import re
import time

from curl_cffi import requests as cffi_requests

from .snapsave import get_media_data as _snapsave
from .utils import limit_caption

log = logging.getLogger("snapsave.extractors.instagram")

COOLDOWN_SECONDS = 3 * 60 * 60
_blocked_until = 0.0


def parse_embed(html: str) -> list[dict] | None:
    """Extract media from the embed page's escaped contextJSON payload."""
    match = re.search(r'"contextJSON":"((?:[^"\\]|\\.)*)"', html)
    if not match:
        return None
    context = json.loads(json.loads('"' + match.group(1) + '"'))
    media = (context.get("gql_data") or {}).get("shortcode_media")
    if not isinstance(media, dict):
        return None

    children = (media.get("edge_sidecar_to_children") or {}).get("edges") or []
    nodes = [
        edge["node"]
        for edge in children
        if isinstance(edge, dict) and isinstance(edge.get("node"), dict)
    ] or [media]

    caption_edges = (media.get("edge_media_to_caption") or {}).get("edges") or []
    caption = None
    if caption_edges:
        node = caption_edges[0].get("node") if isinstance(caption_edges[0], dict) else None
        if isinstance(node, dict):
            caption = limit_caption(node.get("text"))

    results = []
    for node in nodes:
        is_video = bool(node.get("is_video"))
        url = node.get("video_url") if is_video else (
            node.get("display_url") or node.get("thumbnail_src")
        )
        if not isinstance(url, str) or not url:
            continue
        thumb = node.get("display_url") or node.get("thumbnail_src")
        results.append(
            {
                "type": "video" if is_video else "image",
                "url": url,
                "caption": None,
                "thumbnail": thumb if isinstance(thumb, str) else (None if is_video else url),
            }
        )

    if not results:
        return None
    results[0]["caption"] = caption
    return results


async def _fetch_instagram(post_url: str) -> list[dict] | None:
    match = re.search(r"instagram\.com/(?:p|reel|reels|tv)/([^/?#]+)", post_url)
    if not match:
        raise ValueError("Could not find Instagram shortcode in URL")
    embed_url = (
        f"https://www.instagram.com/p/{match.group(1)}/embed/captioned/"
    )
    async with cffi_requests.AsyncSession(
        impersonate="chrome", timeout=30
    ) as session:
        response = await session.get(embed_url)
        response.raise_for_status()
        return parse_embed(response.text)


async def get_media_data(post_url: str) -> dict:
    """Try Instagram directly, then fall back to SnapSave for three hours."""
    global _blocked_until
    if time.monotonic() >= _blocked_until:
        reason = "No media found in Instagram embed page"
        try:
            results = await _fetch_instagram(post_url)
        except Exception as exc:
            results = None
            reason = str(exc).strip() or type(exc).__name__
            log.warning("Instagram direct failed: %s", reason)
        if results:
            return {"results": results}
        _blocked_until = time.monotonic() + COOLDOWN_SECONDS
        log.warning(
            "Instagram direct failed (%s); using SnapSave and skipping Instagram for 3 hours",
            reason,
        )
        fallback = await _snapsave(post_url)
        if "results" in fallback:
            return fallback
        fallback_error = (
            str(fallback.get("error") or "SnapSave failed").lstrip("❌ ").strip()
        )
        return {
            "error": (
                f"❌ Instagram direct failed: {reason[:100]}; "
                f"SnapSave: {fallback_error[:100]}"
            )
        }
    return await _snapsave(post_url)
