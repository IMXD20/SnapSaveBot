import base64
import hashlib
import json
import os
import subprocess
import tempfile
import urllib.parse

import requests


# ---------------------------------------------------------------------------
# SnapTik secret key (reconstructed from snaptik.app/js/core.min.js)
# JS: l+s+n+h+_ where:
#   l = [115,110,52,112].map(charCode)  → "sn4p"
#   s = "s0j^" each char +1            → "t1k_"
#   n = atob("djNyMQ==")               → "v3r1"
#   h = "fy20"
#   _ = [50,54].map(charCode)          → "26"
# ---------------------------------------------------------------------------
def _build_secret_key() -> str:
    l = "".join(chr(c) for c in [115, 110, 52, 112])
    s = "".join(chr(ord(c) + 1) for c in "s0j^")
    n = base64.b64decode("djNyMQ==").decode()
    h = "fy20"
    _ = "".join(chr(c) for c in [50, 54])
    return l + s + n + h + _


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
# AES-256-CBC decrypt via OpenSSL subprocess (no external Python crypto deps)
# ---------------------------------------------------------------------------
def _aes_cbc_decrypt(key: bytes, iv: bytes, ciphertext: bytes) -> bytes:
    """Decrypt AES-256-CBC using the system openssl binary."""
    with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f:
        f.write(ciphertext)
        ct_path = f.name
    out_path = ct_path + ".out"
    try:
        subprocess.run(
            [
                "openssl", "enc", "-aes-256-cbc", "-d",
                "-K", key.hex(),
                "-iv", iv.hex(),
                "-in", ct_path,
                "-out", out_path,
                "-nopad",
            ],
            capture_output=True,
            check=True,
        )
        with open(out_path, "rb") as f:
            return f.read()
    except subprocess.CalledProcessError:
        return b""
    finally:
        for p in (ct_path, out_path):
            try:
                os.unlink(p)
            except OSError:
                pass


def _pkcs7_unpad(data: bytes) -> bytes:
    if not data:
        return data
    pad_len = data[-1]
    if 1 <= pad_len <= 16 and all(b == pad_len for b in data[-pad_len:]):
        return data[:-pad_len]
    return data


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
def _get_x_verify() -> str:
    """
    1. POST /api/token  → {id, p}  (p is AES-256-CBC encrypted challenge)
    2. Decrypt p with SHA-256(secret_key + ":" + id) as key
    3. Solve the embedded math challenge
    4. Return  id:answer:_e:_h  (used as X-Verify header)
    """
    resp = requests.post(
        "https://snaptik.app/api/token",
        headers=_BASE_HEADERS,
        data="{}",
        timeout=20,
    )
    resp.raise_for_status()
    token_data = resp.json()

    token_id: str = token_data["id"]
    p: str = token_data["p"]

    aes_key = hashlib.sha256((_SECRET_KEY + ":" + token_id).encode()).digest()
    cipher_data = base64.b64decode(p)
    iv, ciphertext = cipher_data[:16], cipher_data[16:]

    decrypted_raw = _aes_cbc_decrypt(aes_key, iv, ciphertext)
    decrypted = _pkcs7_unpad(decrypted_raw)
    challenge = json.loads(decrypted.decode("utf-8"))

    _e = challenge.pop("_e")
    _h = challenge.pop("_h")
    answer = _solve_challenge(challenge)

    return f"{token_id}:{answer}:{_e}:{_h}"


# ---------------------------------------------------------------------------
# yt-dlp helpers (unchanged from original)
# ---------------------------------------------------------------------------
def __is_ytdlp(post_url: str) -> bool:
    """Determine if the URL resolves to a direct /video/ path (needs yt-dlp)."""
    try:
        r = requests.head(post_url, timeout=10, allow_redirects=False)
        loc = r.headers.get("location", "")
        parts = loc.split("/")
        if len(parts) > 4:
            return parts[4] == "video"
    except requests.RequestException:
        pass
    return False


async def get_ytdlp_info(post_url: str) -> dict:
    """Get video info using yt-dlp without downloading (for inline queries)."""
    try:
        ps = subprocess.Popen(
            ["yt-dlp", "--no-warnings", "--no-check-certificate", "--dump-json", post_url],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        stdout, stderr = ps.communicate()
        if ps.returncode != 0:
            return {"error": f"Failed to get video info: {stderr.decode()[:100]}"}
        info = json.loads(stdout.decode())
        return {
            "url": info.get("url"),
            "title": info.get("title"),
            "thumbnail": info.get("thumbnail"),
            "duration": info.get("duration"),
            "width": info.get("width"),
            "height": info.get("height"),
        }
    except Exception as e:
        return {"error": f"Failed to parse video info: {str(e)[:100]}"}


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
    if __is_ytdlp(post_url) and hq_video:
        return {"results": [{"type": "ytdlp", "url": post_url}]}

    # --- Step 1: obtain X-Verify token ---
    try:
        x_verify = _get_x_verify()
    except Exception as e:
        return {"error": f"❌ Failed to retrieve token from SnapTik: {str(e)[:120]}"}

    # --- Step 2: call the extract API ---
    extract_headers = {
        **_BASE_HEADERS,
        "Content-Type": "",          # not needed for GET
        "X-Verify": x_verify,
    }
    extract_url = "https://snaptik.app/api/extract?url=" + urllib.parse.quote(post_url, safe="")

    try:
        resp = requests.get(extract_url, headers=extract_headers, timeout=30)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as e:
        return {"error": f"❌ Network error: {str(e)[:100]}"}

    if not data.get("success"):
        return {"error": f"❌ SnapTik error: {data.get('error', 'Unknown error')}"}

    media = data.get("data", {})
    media_type = media.get("type", "video")
    caption = media.get("title") or "TikTok Video"
    thumbnail = media.get("thumbnail", "https://placehold.co/300x400?text=No+Thumbnail")

    # --- Slideshow / photo post ---
    if media_type == "image":
        slides = media.get("images") or media.get("slides") or []
        if not slides:
            return {"error": "❌ No images found in slideshow"}
        return {
            "results": [
                {
                    "type": "image",
                    "url": (slide if isinstance(slide, str) else slide.get("url", "")),
                    "caption": caption,
                    "thumbnail": (slide if isinstance(slide, str) else slide.get("url", "")),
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
