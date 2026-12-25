import os
import io


def limit_caption(value: str | None) -> str | None:
    """Keep at most two explicit lines and 40 characters, including an ellipsis."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    lines = text.splitlines()
    shortened = "\n".join(lines[:2])
    if len(lines) > 2 or len(shortened) > 40:
        return shortened[:39].rstrip() + "…"
    return shortened
import uuid
import json
import time
import asyncio
import logging
import tempfile
import httpx
import subprocess

log = logging.getLogger("snapsave.extractors")

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
}


def generate_random_filename(ext: str) -> str:
    """Generate a random filename with the given extension"""
    return f"{uuid.uuid4().hex}.{ext}"


async def _req(client, method, url, *, retries=3, sleep=1, **kw):
    for attempt in range(1, retries + 1):
        try:
            r = await client.request(method, url, **kw)
            r.raise_for_status()
            return r
        except httpx.HTTPError as e:
            if attempt == retries:
                raise
            log.warning("request retry %d/%d: %s", attempt, retries, e)
            await asyncio.sleep(sleep)


def download_content(url: str, *, retries: int = 3, sleep: float = 1) -> bytes:
    """Download content from a URL and return bytes. Retries on network errors."""
    log.debug("downloading %s", url)
    for attempt in range(1, retries + 1):
        try:
            r = httpx.get(url, headers=_HEADERS, timeout=30, follow_redirects=True)
            r.raise_for_status()
            return r.content
        except httpx.HTTPError as e:
            if attempt == retries:
                raise
            log.warning("download retry %d/%d: %s", attempt, retries, e)
            time.sleep(sleep)


def url_to_io_file(url: str, ext: str) -> io.BytesIO:
    f = io.BytesIO(download_content(url))
    f.name = generate_random_filename(ext)
    return f


def url_to_disk_file(url: str, ext: str) -> str:
    filepath = os.path.join(tempfile.gettempdir(), generate_random_filename(ext))
    with open(filepath, "wb") as f:
        f.write(download_content(url))
    return filepath


def get_video_metadata(video_path: str, make_thumb: bool = True):
    """Return (thumb_path, duration, width, height). ffmpeg frame grab is optional."""
    try:
        cmd = [
            "ffprobe",
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            video_path,
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        data = json.loads(result.stdout)

        video_stream = next(
            (s for s in data["streams"] if s["codec_type"] == "video"), None
        )
        if not video_stream:
            return None, None, None, None

        duration = float(data["format"].get("duration", 0))
        width = int(video_stream.get("width", 0))
        height = int(video_stream.get("height", 0))

        if not make_thumb:
            return None, int(duration), width, height

        thumbnail_full_path = os.path.join(
            tempfile.gettempdir(), generate_random_filename("jpg")
        )
        cmd = [
            "ffmpeg",
            "-i",
            video_path,
            "-ss",
            str(duration / 2),
            "-vframes",
            "1",
            "-y",
            thumbnail_full_path,
        ]
        subprocess.run(cmd, capture_output=True, check=True)
        return thumbnail_full_path, int(duration), width, height
    except Exception:
        return None, None, None, None


def cleanup_file(filepath: str):
    try:
        if os.path.exists(filepath):
            os.remove(filepath)
    except OSError:
        pass
