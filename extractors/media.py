"""Route post URLs to their media providers."""

import logging
import re
from urllib.parse import urlsplit

from .onegrab import get_media_data as _onegrab
from .snapinsta import get_media_data as _snapinsta

from .x import POST_HOST, get_media_data as _x

log = logging.getLogger("snapsave.extractors")


async def get_media_data(url: str) -> dict:
    host = urlsplit(url).hostname or ""
    if re.fullmatch(POST_HOST, host):
        return await _x(url)

    data = await _onegrab(url)
    if "error" in data and (host == "instagram.com" or host.endswith(".instagram.com")):
        log.warning("onegrab failed for %s, trying snapinsta", url)
        fallback = await _snapinsta(url)
        if "results" in fallback:
            return fallback
    return data
