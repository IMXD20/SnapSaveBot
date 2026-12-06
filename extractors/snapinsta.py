"""SnapInsta extractor — Instagram fallback when onegrab fails."""

import base64
import html
import json
import re
import urllib.parse

import httpx

BASE = "https://snapinsta.to"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Referer": BASE + "/",
    "X-Requested-With": "XMLHttpRequest",
}


def _unpack(js: str) -> str:
    """Reverse the site's packer: }("<payload>",a,"<digits>",<shift>,<base>,r)"""
    body = js[js.rindex("}(") + 2: js.rindex("))")]
    m = re.match(r'"(.*)",(\d+),"([^"]*)",(\d+),(\d+),(\d+)$', body, re.S)
    payload, digits = m.group(1), m.group(3)
    shift, base = int(m.group(4)), int(m.group(5))
    chars = []
    for seg in payload.split(digits[base]):
        if seg:
            code = int("".join(str(digits.index(c)) for c in seg), base)
            chars.append(chr(code - shift))
    return urllib.parse.unquote(html.unescape("".join(chars)))


def _jwt(link: str) -> dict:
    """The download link's token is a JWT holding the direct CDN url."""
    token = re.search(r"token=([^&]+)", link).group(1)
    body = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))


async def get_media_data(post_url: str) -> dict:
    """Same contract as extractors.onegrab: {"results": [...]} or {"error": ...}."""
    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=60) as client:
            token = (
                await client.post(f"{BASE}/api/userverify", data={"url": post_url})
            ).json()["token"]
            resp = await client.post(
                f"{BASE}/api/ajaxSearch",
                data={
                    "q": post_url,
                    "t": "media",
                    "v": "v2",
                    "lang": "en",
                    "cftoken": token,
                    "html": "",
                },
            )
            resp.raise_for_status()
            data = resp.json()["data"]

        page = _unpack(data) if "eval(function" in data else data
        links = re.findall(
            r'href="(https://dl\.snapcdn\.app/get\?token=[^"]+)"',
            page.replace('\\"', '"'),
        )
    except (httpx.HTTPError, ValueError, KeyError, IndexError) as e:
        return {"error": f"❌ SnapInsta error: {str(e)[:100]}"}

    results = []
    for link in links:
        try:
            direct = _jwt(link).get("url")
        except (ValueError, KeyError, IndexError):
            continue
        if not direct:
            continue
        kind = "video" if direct.split("?")[0].endswith(".mp4") else "image"
        results.append(
            {
                "type": kind,
                "url": direct,
                "caption": None,
                "thumbnail": direct if kind == "image" else None,
            }
        )

    if not results:
        return {"error": "❌ SnapInsta found no media"}
    return {"results": results}
