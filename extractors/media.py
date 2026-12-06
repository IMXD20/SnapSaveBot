"""Provider dispatch: onegrab first, SnapInsta as an Instagram-only fallback."""

import logging

from .onegrab import get_media_data as _onegrab
from .snapinsta import get_media_data as _snapinsta

log = logging.getLogger("snapsave.extractors")


async def get_media_data(url: str) -> dict:
    data = await _onegrab(url)
    if "error" in data and "instagram.com" in url:
        log.warning("onegrab failed for %s, trying snapinsta", url)
        fallback = await _snapinsta(url)
        if "results" in fallback:
            return fallback
    return data
