"""
SnapTik (TikTok) — compact reference. NOT used by the bot.

Flow:
    POST /api/token            -> {"id": str, "p": base64(iv + ciphertext)}
    key   = sha256("sn4pt1k_v3r1fy2026:" + id)          # AES-256-CBC
    plain = JSON math challenge, carrying _e and _h
    X-Verify = f"{id}:{answer}:{_e}:{_h}"
    GET /api/extract?url=<post_url> with X-Verify -> {"success", "data": {...}}

`data.images` marks a slideshow; otherwise use hdDownloadUrl / downloadUrl
(hdDownloadUrl may be relative, e.g. /api/hd?token=...).

Requires: httpx, pycryptodome
"""

import base64
import hashlib
import json

import httpx
from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad

SECRET = "sn4pt1k_v3r1fy2026"
TOKEN_URL = "https://snaptik.app/api/token"
EXTRACT_URL = "https://snaptik.app/api/extract"
HEADERS = {
    "origin": "https://snaptik.app",
    "referer": "https://snaptik.app/en3",
    "x-requested-with": "XMLHttpRequest",
    "content-type": "application/json",
}


def solve(c: dict) -> int:
    """Mirror of the JS switch-case that guards the token."""
    t = c["t"]
    if t == "b":
        return (c["a"] ^ c["b"]) >> c["s"] & 255
    if t == "r":
        return sum(c["n"]) * 2 + 1
    if t == "c":
        return ord(c["w"][c["i"]]) * c["m"]
    if t == "m":
        return (c["a"] + c["b"]) % 100 * c["c"]
    if t == "n":
        return c["a"] * c["b"] + c["b"] * c["c"] + c["c"] * c["a"] - c["a"]
    raise ValueError(f"unknown challenge: {t!r}")


def x_verify(client: httpx.Client) -> str:
    tok = client.post(TOKEN_URL, content=b"{}", headers=HEADERS).json()
    raw = base64.b64decode(tok["p"])
    key = hashlib.sha256(f"{SECRET}:{tok['id']}".encode()).digest()
    plain = unpad(AES.new(key, AES.MODE_CBC, raw[:16]).decrypt(raw[16:]), 16)
    challenge = json.loads(plain)
    e, h = challenge.pop("_e"), challenge.pop("_h")
    return f"{tok['id']}:{solve(challenge)}:{e}:{h}"


def extract(post_url: str) -> dict:
    """Return {"type": "video"|"images", "urls": [...], "title": str}."""
    with httpx.Client(timeout=30) as client:
        headers = {**HEADERS, "X-Verify": x_verify(client)}
        payload = client.get(
            EXTRACT_URL, params={"url": post_url}, headers=headers
        ).json()

    if not payload.get("success"):
        return {"error": payload.get("error", "extract failed")}

    data = payload.get("data", {})
    if data.get("images") or data.get("slides"):
        return {
            "type": "images",
            "urls": data.get("images") or data.get("slides"),
            "title": data.get("title", ""),
        }

    hd = data.get("hdDownloadUrl")
    url = hd if hd and not hd.startswith("/") else data.get("downloadUrl") or hd
    return {"type": "video", "urls": [url], "title": data.get("title", "")}
