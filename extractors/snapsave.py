"""SnapSave extractor — Instagram media via snapsave.app."""

import asyncio
import base64
import json
import re
from urllib.parse import urlsplit

import httpx

from .utils import limit_caption

BASE = "https://snapsave.app"
MAX_RETRIES = 3
RETRY_DELAY_SECONDS = 2
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
    ),
    "Origin": BASE,
    "Referer": BASE + "/",
    "X-Requested-With": "XMLHttpRequest",
}

VIDEO_EXTS = {".mp4", ".m4v", ".mov", ".webm", ".mkv"}

# SnapSave returns an eval-packed script that calls a custom base-N decoder:
# eval(function(h,u,n,t,e,r){...}("payload",u,"alphabet",shift,base,r))
_PACKED_RE = re.compile(
    r'"([^"]*)",(\d+),"([^"]*)",(\d+),(\d+),(\d+)$', re.S
)


def _decode_packed(payload: str, alphabet: str, shift: int, base: int) -> str:
    """Reverse SnapSave's base-N packed string into the decoded script."""
    delimiter = alphabet[base]
    digits = []
    current = 0
    started = False
    for ch in payload:
        if ch == delimiter:
            if started:
                digits.append(current)
            current = 0
            started = False
            continue
        idx = alphabet.find(ch)
        if idx < 0:
            raise ValueError("Unexpected character in packed payload")
        current = current * base + idx
        started = True
    if started:
        digits.append(current)

    text = "".join(chr(value - shift) for value in digits)
    # Mirror decodeURIComponent(escape(text)): bytes -> UTF-8.
    if text and all(ord(c) < 256 for c in text):
        try:
            text = bytes(ord(c) for c in text).decode("utf-8")
        except UnicodeDecodeError:
            pass
    return text


def _unpack(js: str) -> str:
    """Unpack the eval(...) script returned by /action.php."""
    start = js.rfind("}(")
    end = js.rfind("))")
    if start < 0 or end < 0:
        return js
    body = js[start + 2 : end]
    match = _PACKED_RE.search(body)
    if not match:
        raise ValueError("Could not parse packed SnapSave response")
    payload, _u, alphabet, shift, base, _r = match.groups()
    return _decode_packed(payload, alphabet, int(shift), int(base))


def _jwt_payload(token: str) -> dict:
    body = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))


def _media_kind(payload: dict, url: str) -> str:
    filename = str(payload.get("filename") or "").lower()
    if filename.endswith(tuple(VIDEO_EXTS)):
        return "video"
    if urlsplit(url).path.lower().endswith(tuple(VIDEO_EXTS)):
        return "video"
    return "image"


def _map_page(page: str) -> list[dict] | None:
    """Extract media items from SnapSave's decoded HTML/JS payload."""
    tokens = re.findall(
        r"https://(?:d\.rapidcdn\.app/(thumb|v2)|dl\.snapcdn\.app/get)\?token=([A-Za-z0-9_.\-]+)",
        page,
    )
    results: list[dict] = []
    thumb_url = None
    seen = set()
    for kind, token in tokens:
        if kind == "thumb":
            try:
                thumb_url = _jwt_payload(token).get("url")
            except (ValueError, KeyError, IndexError):
                thumb_url = None
            continue
        try:
            payload = _jwt_payload(token)
        except (ValueError, KeyError, IndexError):
            continue
        direct = payload.get("url")
        if not isinstance(direct, str) or not direct or direct in seen:
            continue
        seen.add(direct)
        media_kind = _media_kind(payload, direct)
        results.append(
            {
                "type": media_kind,
                "url": direct,
                "caption": None,
                "thumbnail": (
                    thumb_url
                    if media_kind == "video"
                    else (thumb_url or direct)
                ),
            }
        )
        thumb_url = None

    if not results:
        return None
    return results


async def get_media_data(post_url: str) -> dict:
    """Same contract as extractors.media: {"results": [...]} or {"error": ...}."""
    try:
        async with httpx.AsyncClient(
            headers=HEADERS, timeout=60, follow_redirects=True
        ) as client:
            for attempt in range(MAX_RETRIES + 1):
                response = await client.post(
                    f"{BASE}/action.php?lang=en", data={"url": post_url}
                )
                if not 500 <= response.status_code <= 509 or attempt == MAX_RETRIES:
                    break
                await asyncio.sleep(RETRY_DELAY_SECONDS)
            response.raise_for_status()
            page = _unpack(response.text)
        results = _map_page(page)
    except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
        return {"error": f"❌ SnapSave error: {str(exc)[:100]}"}

    if not results:
        return {"error": "❌ SnapSave found no media"}

    caption = None
    try:
        title = re.search(
            r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)',
            page,
            re.I,
        )
        if title:
            caption = limit_caption(title.group(1))
    except Exception:
        caption = None
    if caption:
        results[0]["caption"] = caption
    return {"results": results}
