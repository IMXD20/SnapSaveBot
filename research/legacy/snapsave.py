"""
SnapSave (Instagram) — compact reference. NOT used by the bot.

Flow:
    POST form `url=<post_url>` to snapsave.app
    -> HTML holding a packed JS string: `...}("<data>",<base>,"<alphabet>",<shift>,<sep>,<len>)`
    -> unpack() reverts the base-conversion obfuscation into real HTML
    -> regex the download anchors out

Media hrefs point at d.rapidcdn.app with a `token=` JWT whose payload `url`
claim is the real CDN link.

Requires: httpx
"""

import re

import httpx

ENDPOINT = "https://snapsave.app/action.php?lang=en"
HEADERS = {"origin": "https://snapsave.app", "referer": "https://snapsave.app/"}

_PACKED = r'escape\(r\)\)\}\("([^"]*)",(\d+),"([^"]*)",(\d+),(\d+),(\d+)\)'
_MEDIA = r'icon-dl(image|video)\\">.*?href=\\"([^"]+)\\"'


def unpack(encoded: str, alphabet: str, base: int, shift: int) -> str:
    """Reverse the site's per-chunk base-N conversion back into a string."""
    out = []
    for chunk in encoded.split(alphabet[base]):
        digits = "".join(str(alphabet.index(c)) for c in chunk if c in alphabet)
        value = sum(int(d) * base**i for i, d in enumerate(reversed(digits)))
        code = value - shift
        if 0 <= code <= 0x10FFFF:
            out.append(chr(code))
    return "".join(out)


def extract(post_url: str) -> list[tuple[str, str]]:
    """Return [(kind, url)] where kind is 'image' or 'video'."""
    html = httpx.post(
        ENDPOINT,
        data={"url": post_url},
        headers=HEADERS,
        timeout=30,
        follow_redirects=True,
    ).text

    packed = re.search(_PACKED, html)
    if not packed:
        return []

    data, _base, alphabet, shift, sep, _len = packed.groups()
    decoded = unpack(data, alphabet, int(sep), int(shift))
    return [(kind, url.replace("\\", "")) for kind, url in re.findall(_MEDIA, decoded)]
