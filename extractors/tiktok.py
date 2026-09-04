import asyncio
import base64
import hashlib
import json
import urllib.parse

import httpx
from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad

from .utils import _req


# ---------------------------------------------------------------------------
# SnapTik secret key
# ---------------------------------------------------------------------------
def _build_secret_key() -> str:
    return "sn4pt1k_v3r1fy2026"


_SECRET_KEY = _build_secret_key()

_BASE_HEADERS = {
    "Accept": "application/json",
    "Content-Type": "application/json",
    "X-Requested-With": "XMLHttpRequest",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Origin": "https://snaptik.app",
    "Referer": "https://snaptik.app/en3",
}


# ---------------------------------------------------------------------------
# AES-256-CBC decrypt using pycryptodome
# ---------------------------------------------------------------------------
def _aes_cbc_decrypt(key: bytes, iv: bytes, ciphertext: bytes) -> bytes:
    """Decrypt AES-256-CBC and strip PKCS7 padding."""
    cipher = AES.new(key, AES.MODE_CBC, iv)
    return unpad(cipher.decrypt(ciphertext), AES.block_size)


# ---------------------------------------------------------------------------
# Challenge solver (mirrors the JS switch-case in core.min.js)
# ---------------------------------------------------------------------------
def _solve_challenge(challenge: dict) -> int:
    t = challenge["t"]
    if t == "b":
        return (challenge["a"] ^ challenge["b"]) >> challenge["s"] & 255
    if t == "r":
        return sum(challenge["n"]) * 2 + 1
    if t == "c":
        return ord(challenge["w"][challenge["i"]]) * challenge["m"]
    if t == "m":
        return (challenge["a"] + challenge["b"]) % 100 * challenge["c"]
    if t == "n":
        a, b, c = challenge["a"], challenge["b"], challenge["c"]
        return a * b + b * c + c * a - a
    raise ValueError(f"Unknown challenge type: {t!r}")


# ---------------------------------------------------------------------------
# Token / X-Verify generation
# ---------------------------------------------------------------------------
async def _get_x_verify() -> str:
    async with httpx.AsyncClient(headers=_BASE_HEADERS) as client:
        resp = await _req(
            client, "POST", "https://snaptik.app/api/token", content=b"{}", timeout=20
        )
    token_data = resp.json()

    token_id: str = token_data["id"]
    p: str = token_data["p"]

    aes_key = hashlib.sha256((_SECRET_KEY + ":" + token_id).encode()).digest()
    cipher_data = base64.b64decode(p)
    iv, ciphertext = cipher_data[:16], cipher_data[16:]

    decrypted = _aes_cbc_decrypt(aes_key, iv, ciphertext)
    challenge = json.loads(decrypted.decode("utf-8"))

    _e = challenge.pop("_e")
    _h = challenge.pop("_h")
    answer = _solve_challenge(challenge)

    return f"{token_id}:{answer}:{_e}:{_h}"


# ---------------------------------------------------------------------------
# yt-dlp helpers
# ---------------------------------------------------------------------------
async def __is_ytdlp(post_url: str) -> bool:
    """Determine if the URL resolves to a direct /video/ path (needs yt-dlp)."""
    try:
        async with httpx.AsyncClient() as client:
            r = await client.head(post_url, timeout=10, follow_redirects=False)
            loc = r.headers.get("location", "")
            return len(loc.split("/")) > 4 and loc.split("/")[4] == "video"
    except httpx.HTTPError:
        pass
    return False


# ---------------------------------------------------------------------------
# Main extractor
# ---------------------------------------------------------------------------
async def get_tiktok_data(post_url: str, hq_video: bool = True) -> dict:
    """
    Extract TikTok media data from a URL via snaptik.app's new JSON API.

    Flow:
        POST /api/token  →  solve AES+math challenge  →  X-Verify header
        GET  /api/extract?url=<post_url>  with X-Verify  →  JSON result

    Returns a dict with:
        {"results": [...]}   on success
        {"error": "..."}     on failure
    """
    is_ytdlp_url = await __is_ytdlp(post_url)
    if is_ytdlp_url and hq_video:
        return {"results": [{"type": "ytdlp", "url": post_url}]}

    # --- Step 1: obtain X-Verify token ---
    try:
        x_verify = await _get_x_verify()
    except Exception as e:
        return {"error": f"❌ Failed to retrieve token from SnapTik: {str(e)[:120]}"}

    # --- Step 2: call the extract API ---
    extract_headers = {
        **_BASE_HEADERS,
        "Content-Type": "",  # not needed for GET
        "X-Verify": x_verify,
    }
    extract_url = "https://snaptik.app/api/extract?url=" + urllib.parse.quote(
        post_url, safe=""
    )

    try:
        async with httpx.AsyncClient() as client:
            resp = await _req(
                client, "GET", extract_url, headers=extract_headers, timeout=30
            )
        data = resp.json()
    except httpx.HTTPError as e:
        return {"error": f"❌ Network error: {str(e)[:100]}"}

    if not data.get("success"):
        return {"error": f"❌ SnapTik error: {data.get('error', 'Unknown error')}"}

    media = data.get("data", {})
    media_type = media.get("type", "video")
    caption = media.get("title") or "TikTok Video"
    thumbnail = media.get("thumbnail", "https://placehold.co/300x400?text=No+Thumbnail")

    # --- Slideshow / photo post ---
    # Check for images array first — it is the reliable indicator of a slideshow.
    # The API may return type="video" or type="photo"/"photoMode" for slideshows,
    # so we don't rely solely on the type field.
    slides = media.get("images") or media.get("slides") or []
    is_slideshow = bool(slides) or media_type in ("image", "photo", "photoMode")
    if is_slideshow:
        if not slides:
            return {"error": "❌ No images found in slideshow"}
        return {
            "results": [
                {
                    "type": "image",
                    "url": (
                        slide
                        if isinstance(slide, str)
                        else slide.get("downloadUrl") or slide.get("url", "")
                    ),
                    "caption": caption,
                    "thumbnail": (
                        slide
                        if isinstance(slide, str)
                        else slide.get("thumbnail") or slide.get("url", "")
                    ),
                }
                for slide in slides
            ]
        }

    # --- Regular video ---
    # Prefer hdDownloadUrl when hq_video is requested, fall back to downloadUrl
    if hq_video:
        hd_token = media.get("hdDownloadUrl")
        if hd_token:
            # hdDownloadUrl may be a relative path like /api/hd?token=...
            if hd_token.startswith("/"):
                video_url = "https://snaptik.app" + hd_token
            else:
                video_url = hd_token
        else:
            video_url = media.get("downloadUrl", "")
    else:
        video_url = media.get("downloadUrl", "") or media.get("hdDownloadUrl", "")

    if not video_url:
        return {"error": "❌ No video URL found in response"}

    return {
        "results": [
            {
                "type": "video",
                "url": video_url,
                "caption": caption,
                "thumbnail": thumbnail,
            }
        ]
    }
