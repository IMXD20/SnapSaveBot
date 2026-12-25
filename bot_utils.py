import os
import sys
import json
import asyncio
import logging
import tempfile

from pyrogram import Client
from pyrogram.types import Message, InputMediaPhoto, InputMediaVideo

from extractors.utils import (
    url_to_io_file,
    url_to_disk_file,
    get_video_metadata,
    cleanup_file,
)

log = logging.getLogger("snapsave.bot_utils")

ALBUM_LIMIT = 10
CAPTION_LIMIT = 40


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _read_ytdlp_caption(work_dir: str, video_path: str | None = None) -> str | None:
    """Build a caption from the .info.json yt-dlp wrote next to the video."""
    candidates = []
    if video_path:
        candidates.append(os.path.splitext(video_path)[0] + ".info.json")
    candidates += [
        os.path.join(work_dir, n) for n in sorted(os.listdir(work_dir)) if n.endswith(".info.json")
    ]

    for path in candidates:
        try:
            with open(path, encoding="utf-8") as f:
                info = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue

        text = (info.get("description") or info.get("title") or "").strip()
        if not text:
            return None
        return text[: CAPTION_LIMIT - 1].rstrip() + "…" if len(text) > CAPTION_LIMIT else text
    return None


def _get_thumb(media: dict) -> str | None:
    """Download the extractor's thumbnail URL to a temp file, if there is one."""
    thumb_url = media.get("thumbnail")
    if not thumb_url:
        return None
    try:
        thumb_io = url_to_io_file(thumb_url, "jpg")
        fd, thumb_path = tempfile.mkstemp(suffix=".jpg")
        with os.fdopen(fd, "wb") as f:
            f.write(thumb_io.read())
        return thumb_path
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Message mode
# ---------------------------------------------------------------------------
async def handle_media_download(client: Client, message: Message, media_data: list) -> None:
    """
    Download and send extracted media.

    media_data: list of dicts with 'type' ('image' | 'video'), 'url',
                optional 'caption' and 'thumbnail'.
    """
    pics: list[InputMediaPhoto] = []
    vids: list[InputMediaVideo] = []
    temp_files: list[str] = []

    for media in media_data:
        if media["type"] == "image":
            io_file = await asyncio.to_thread(url_to_io_file, media["url"], "jpg")
            pics.append(InputMediaPhoto(io_file, caption=media.get("caption")))
            continue

        if media["type"] != "video":
            continue

        path = await asyncio.to_thread(url_to_disk_file, media["url"], "mp4")
        if not path or not os.path.exists(path) or os.path.getsize(path) == 0:
            continue
        temp_files.append(path)

        thumb = await asyncio.to_thread(_get_thumb, media)
        frame, duration, width, height = await asyncio.to_thread(
            get_video_metadata, path, make_thumb=thumb is None
        )
        thumb = thumb or frame
        if thumb:
            temp_files.append(thumb)

        vids.append(
            InputMediaVideo(
                path,
                thumb=thumb,
                duration=duration,
                width=width,
                height=height,
                caption=media.get("caption"),
            )
        )

    try:
        for group in (pics, vids):
            for i in range(0, len(group), ALBUM_LIMIT):
                await message.reply_media_group(group[i : i + ALBUM_LIMIT], quote=True)
    except Exception as e:
        log.error("send failed: %s", str(e)[:200])
        await message.reply(f"❌ Error: {str(e)[:200]}", quote=True)
    finally:
        for path in temp_files:
            cleanup_file(path)


# ---------------------------------------------------------------------------
# Inline mode
# ---------------------------------------------------------------------------
async def build_inline_video(media: dict) -> tuple[str, str | None, int | None, int | None, int | None]:
    """Download a video + thumbnail for an inline edit. Returns a cleanup tuple."""
    path = await asyncio.to_thread(url_to_disk_file, media["url"], "mp4")
    if not path or not os.path.exists(path) or os.path.getsize(path) == 0:
        raise RuntimeError("video download failed")

    thumb = await asyncio.to_thread(_get_thumb, media)
    frame, duration, width, height = await asyncio.to_thread(
        get_video_metadata, path, make_thumb=thumb is None
    )
    return path, thumb or frame, duration, width, height


async def build_inline_photo(media_list: list[dict]) -> tuple[str, list[str]]:
    """Download a single inline photo and return its path for cleanup."""
    urls = [m["url"] for m in media_list if m.get("type") == "image"]
    if len(urls) != 1:
        raise ValueError("expected exactly one image")
    path = await asyncio.to_thread(url_to_disk_file, urls[0], "jpg")
    if not path or not os.path.exists(path) or os.path.getsize(path) == 0:
        raise RuntimeError("image download failed")
    return path, [path]



# ---------------------------------------------------------------------------
# TikTok via yt-dlp
# ---------------------------------------------------------------------------
async def download_as_ytdlp(client: Client, message: Message, post_url: str) -> bool:
    """Download a TikTok video with yt-dlp and send it. False means it failed."""
    work_dir = tempfile.mkdtemp()

    try:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "yt_dlp",
            "--no-warnings",
            "--no-playlist",
            "--write-info-json",
            "-o",
            os.path.join(work_dir, "%(id)s.%(ext)s"),
            post_url,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await process.communicate()

        files = [
            f
            for f in os.listdir(work_dir)
            if f.endswith((".mp4", ".mkv", ".webm", ".mov"))
        ]
        if process.returncode != 0 or not files:
            log.warning("yt-dlp failed: %s", stderr.decode()[:200])
            return False

        video_path = os.path.join(work_dir, files[0])
        caption = await asyncio.to_thread(_read_ytdlp_caption, work_dir, video_path)
        thumb_path, duration, width, height = await asyncio.to_thread(
            get_video_metadata, video_path
        )

        await message.reply_video(
            video_path,
            thumb=thumb_path,
            duration=duration,
            width=width,
            height=height,
            caption=caption,
            quote=True,
        )
        return True
    except Exception as e:
        log.warning("yt-dlp error: %s", str(e)[:200])
        return False
    finally:
        for f in os.listdir(work_dir):
            cleanup_file(os.path.join(work_dir, f))
        try:
            os.rmdir(work_dir)
        except OSError:
            pass
