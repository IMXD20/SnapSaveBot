# Legacy references

Hand-written, minimal notes on the two providers this bot used before moving to
onegrab. **Not imported by the bot** — no package wiring, no shared helpers.

| File | Provider | Needs |
|---|---|---|
| `snapsave.py` | SnapSave (Instagram) | `httpx` |
| `snaptik.py` | SnapTik (TikTok) | `httpx`, `pycryptodome` |

Neither dependency is in `requirements.txt` on purpose. Run them standalone:

```sh
python research/legacy/snapsave.py   # or import from this folder
```

## snapsave.py

`POST https://snapsave.app/action.php?lang=en` with form `url=<post_url>` returns
HTML containing a packed JS call
`...}("<data>",<base>,"<alphabet>",<shift>,<sep>,<len>)`.

`unpack()` reverses it: split the payload on `alphabet[sep]`, map each character to
its index in `alphabet`, read the digits as base-`sep`, subtract `shift`, and the
result is a code point. Concatenating the code points yields the real HTML, which is
then regexed for `icon-dl(image|video)` anchors.

Those anchors point at `d.rapidcdn.app/v2?token=<JWT>`; the JWT payload's `url`
claim (base64url, no signature check) is the direct CDN link.

Status: still functional as of 2026-11-13 (returned a valid rapidcdn URL).

## snaptik.py

1. `POST https://snaptik.app/api/token` → `{"id", "p"}`
2. `p` is base64 of `iv(16) || ciphertext`; AES-256-CBC key is
   `sha256("sn4pt1k_v3r1fy2026:" + id)`
3. The plaintext is a math challenge plus `_e` / `_h`; `solve()` mirrors the JS
   switch-case (`b`, `r`, `c`, `m`, `n`)
4. `X-Verify: <id>:<answer>:<_e>:<_h>` authorises
   `GET /api/extract?url=<post_url>`
5. `data.images` means slideshow; otherwise `hdDownloadUrl` (may be relative
   `/api/hd?token=...`) or `downloadUrl`

Status: handshake succeeds as of 2026-11-13, but extraction returned
"Video not found or unavailable" for the sample URL — likely provider-side or IP
related. Treat as a starting point, not a working fallback.

## Removed for good

The FastAPI REST wrapper (`/instagram`, `/tiktok`, `x-api-key`) and the
`insta_debug.py` scratch script were deleted outright, along with `fastapi`,
`uvicorn`, `yt-dlp` and `pycryptodome` from `requirements.txt`.
