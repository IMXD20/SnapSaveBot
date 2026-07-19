import os
import asyncio
import tempfile
from pyrogram import Client
from pyrogram.types import Message, InputMediaPhoto, InputMediaVideo
from extractors.utils import url_to_io_file, url_to_disk_file, get_video_metadata, cleanup_file


def _get_thumb(media: dict) -> str | None:
    """
    Return a local thumbnail path for a video media item.

    Priority:
      1. thumbnail URL from the extractor result  → download to a temp file
      2. ffmpeg frame extraction from the video file (fallback)

    The caller is responsible for deleting the returned file.
    """
    thumb_url: str | None = media.get("thumbnail")
    if thumb_url:
        try:
            thumb_io = url_to_io_file(thumb_url, "jpg")
            fd, thumb_path = tempfile.mkstemp(suffix=".jpg")
            with os.fdopen(fd, "wb") as f:
                f.write(thumb_io.read())
            return thumb_path
        except Exception:
            pass  # fall through to ffmpeg
    return None


async def handle_media_download(client: Client, message: Message, media_data: list):
    """
    Generic handler to download and send media.
    media_data: list of dicts with 'type' ('image' or 'video'),
                'url', optional 'caption', optional 'thumbnail'.
    """
    pics = []
    vids = []
    video_files = []   # paths to clean up

    for media in media_data:
        if media["type"] == "image":
            pics.append(InputMediaPhoto(
                url_to_io_file(media["url"], "jpg"),
                caption=media.get("caption"),
            ))

        elif media["type"] == "video":
            video_path = url_to_disk_file(media["url"], "mp4")

            if not video_path or not os.path.exists(video_path) or os.path.getsize(video_path) == 0:
                continue

            video_files.append(video_path)

            # Try thumbnail URL first, then fall back to ffmpeg
            thumb_path = _get_thumb(media)
            if thumb_path:
                video_files.append(thumb_path)
                # Still extract duration/dimensions via ffprobe (no thumbnail needed)
                _, duration, width, height = get_video_metadata(video_path)
            else:
                thumb_path, duration, width, height = get_video_metadata(video_path)
                if thumb_path:
                    video_files.append(thumb_path)

            vids.append(InputMediaVideo(
                video_path,
                thumb=thumb_path,
                duration=duration,
                width=width,
                height=height,
                caption=media.get("caption"),
            ))

    # Split into chunks of 10 (Telegram limit)
    pic_chunks = [pics[i: i + 10] for i in range(0, len(pics), 10)]
    vid_chunks = [vids[i: i + 10] for i in range(0, len(vids), 10)]

    try:
        for chunk in pic_chunks:
            if chunk:
                await message.reply_media_group(chunk, quote=True)

        for chunk in vid_chunks:
            if chunk:
                await message.reply_media_group(chunk, quote=True)

    except Exception as e:
        await message.reply(f"❌ Error: {str(e)[:200]}", quote=True)
    finally:
        for path in video_files:
            cleanup_file(path)


async def download_as_ytdlp(client: Client, message: Message, post_url: str):
    """Download video using yt-dlp and send it."""

    request_dir = tempfile.mkdtemp()
    output_template = os.path.join(request_dir, "%(title)s.%(ext)s")

    process = await asyncio.create_subprocess_exec(
        "yt-dlp",
        "--no-warnings",
        "--no-check-certificate",
        "-o", output_template,
        post_url,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    _, stderr = await process.communicate()

    if process.returncode != 0:
        await message.reply(
            f"❌ yt-dlp failed: `{stderr.decode()[:200]}`", quote=True
        )
        try:
            os.rmdir(request_dir)
        except OSError:
            pass
        return

    video_files = [
        f for f in os.listdir(request_dir)
        if f.endswith((".mp4", ".mkv", ".webm", ".mov"))
    ]

    if not video_files:
        await message.reply("❌ No video file found after download.", quote=True)
        try:
            os.rmdir(request_dir)
        except OSError:
            pass
        return

    video_path = os.path.join(request_dir, video_files[0])
    thumbnail_path, duration, width, height = get_video_metadata(video_path)

    try:
        await message.reply_video(
            video_path,
            thumb=thumbnail_path,
            duration=duration,
            width=width,
            height=height,
            quote=True,
        )
    finally:
        cleanup_file(video_path)
        if thumbnail_path:
            cleanup_file(thumbnail_path)
        try:
            os.rmdir(request_dir)
        except OSError:
            pass
