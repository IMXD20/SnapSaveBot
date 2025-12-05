import hashlib
import re
import time
import requests
from .utils import decode_x, extract_js_args


def _extract_from_fastdl(post_url: str) -> dict:
    """Primary extractor using fastdl.app API; returns {'results': [...]} or {'error': str}."""
    headers = {
        "accept": "application/json, text/plain, */*",
        "accept-language": "en-US,en;q=0.9",
        "content-type": "application/x-www-form-urlencoded;charset=UTF-8",
        "origin": "https://fastdl.app",
        "referer": "https://fastdl.app/",
        "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    }

    now_ms = int(time.time() * 1000)
    payload = {
        "sf_url": post_url,
        "ts": now_ms,
        "_ts": now_ms,
        "_tsc": 0,
        "_s": hashlib.sha256(post_url.encode()).hexdigest(),
    }

    try:
        response = requests.post(
            "https://api-wh.fastdl.app/api/convert",
            data=payload,
            headers=headers,
            timeout=30,
        )
        response.raise_for_status()
    except requests.RequestException as e:
        return {"error": f"❌ FastDL network error: {str(e)[:100]}"}

    try:
        data = response.json()
    except ValueError:
        return {"error": "❌ FastDL: invalid JSON response"}

    if not isinstance(data, list) or not data:
        return {"error": "❌ FastDL: no media found"}

    formatted_results = []
    for item in data:
        entries = item.get("url") or []
        for entry in entries:
            media_url = entry.get("url") or entry.get("src")
            if not media_url:
                continue

            ext = (entry.get("ext") or entry.get("type") or "").lower()
            media_type = "video" if ext in {"mp4", "mov", "mkv", "webm"} else "image"

            formatted_results.append({
                "type": media_type,
                "url": media_url,
            })

    if not formatted_results:
        return {"error": "❌ FastDL: could not parse media"}

    return {"results": formatted_results}


def _extract_from_snapsave(post_url: str) -> dict:
    """Secondary extractor using snapsave.app (previous implementation)."""
    headers = {
        "accept": "*/*",
        "accept-language": "en-US,en;q=0.9",
        "origin": "https://snapsave.app",
        "referer": "https://snapsave.app/",
        "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    }

    try:
        response = requests.post(
            "https://snapsave.app/action.php?lang=en",
            data={"url": post_url},
            headers=headers,
            timeout=30,
        )
        response.raise_for_status()
    except requests.RequestException as e:
        return {"error": f"❌ Network error: {str(e)[:100]}"}

    encoded_string, base, alphabet, shift, offset, length = extract_js_args(response.text)

    if not all([encoded_string, base, alphabet, shift is not None, offset is not None, length is not None]):
        return {"error": "❌ Failed to extract media info"}

    result = decode_x(encoded_string, base, alphabet, shift, offset, length)

    if not result:
        return {"error": "❌ Failed to decode media info"}

    regex = r'class=\\"icon icon-dl(image|video)\\">.*?<a[^>]+href=\\"([^"]+)\\"'
    medias = re.findall(regex, result)

    if not medias:
        return {"error": "❌ No media found in the post"}

    formatted_results = []
    for media_type, url in medias:
        formatted_results.append({
            "type": media_type,
            "url": url.replace("\\", ""),
        })

    return {"results": formatted_results}


async def get_instagram_data(post_url: str) -> dict:
    """Extract Instagram media; try FastDL first, fall back to SnapSave on failure."""
    fastdl_result = _extract_from_fastdl(post_url)
    if fastdl_result.get("results"):
        return fastdl_result

    snapsave_result = _extract_from_snapsave(post_url)
    if snapsave_result.get("results"):
        return snapsave_result

    return {"error": fastdl_result.get("error") or snapsave_result.get("error") or "❌ Failed to extract media"}

