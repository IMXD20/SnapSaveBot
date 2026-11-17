"""Console logging setup: clean INFO output, third-party noise muted."""

import logging
import os

LOG_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)-14s | %(message)s"
DATE_FORMAT = "%H:%M:%S"

# Loggers that flood the console with INFO/DEBUG chatter.
NOISY_LOGGERS = (
    "pyrogram",
    "pyroblack",
    "httpx",
    "httpcore",
    "hpack",
    "yt_dlp",
    "PIL",
    "urllib3",
    "asyncio",
    "aiosqlite",
)


def setup_logging(level: int | None = None) -> None:
    """Configure root logging once; call before any client starts."""
    if level is None:
        level = getattr(logging, os.getenv("LOG_LEVEL", "INFO").upper(), logging.INFO)

    logging.basicConfig(
        level=level,
        format=LOG_FORMAT,
        datefmt=DATE_FORMAT,
        force=True,
    )

    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(max(level, logging.WARNING))

    # Our own loggers always follow LOG_LEVEL.
    logging.getLogger("snapsave").setLevel(level)
