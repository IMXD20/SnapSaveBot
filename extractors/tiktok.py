import httpx

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}


async def is_slideshow(post_url: str) -> bool:
    """
    Tell a TikTok photo album apart from a video post.

    Albums live under `/photo/<id>`, videos under `/video/<id>`. Short links
    (vt.tiktok.com) are resolved once to see which one they land on.

    Video posts are handled by yt-dlp; albums need the onegrab API.
    """
    if "/photo/" in post_url:
        return True
    if "/video/" in post_url:
        return False

    try:
        async with httpx.AsyncClient(headers=_HEADERS, timeout=15) as client:
            resp = await client.head(post_url, follow_redirects=False)
            target = resp.headers.get("location", "")
            if not target:
                # HEAD blocked or already final: follow the chain instead
                resp = await client.get(post_url, follow_redirects=True)
                target = str(resp.url)
    except httpx.HTTPError:
        return False

    return "/photo/" in target
