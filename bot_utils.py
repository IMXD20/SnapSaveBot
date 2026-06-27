import os
import asyncio
import tempfile
from pyrogram import Client
from pyrogram.types import Message, InputMediaPhoto, InputMediaVideo
from extractors.utils import url_to_io_file, url_to_disk_file, get_video_metadata, cleanup_file

async def handle_media_download(client: Client, message: Message, media_data: list):
    """
    Generic handler to download and send media.
    media_data: list of dicts with 'type' ('image' or 'video') and 'url'.
    """
    pics = []
    vids = []
    video_files = []

    for media in media_data:
        if media["type"] == "image":
            pics.append(InputMediaPhoto(url_to_io_file(media["url"], "jpg")))
        elif media["type"] == "video":
            video_path = url_to_disk_file(media["url"], "mp4")
            
            if not video_path or not os.path.exists(video_path) or os.path.getsize(video_path) == 0:
                continue
                
            video_files.append(video_path)

            thumbnail_path, duration, width, height = get_video_metadata(video_path)

            video_media = InputMediaVideo(
                video_path,
                thumb=thumbnail_path,
                duration=duration,
                width=width,
                height=height,
                caption=media.get("caption")
            )
            vids.append(video_media)

            if thumbnail_path:
                video_files.append(thumbnail_path)

    # Split media into chunks of 10 items
    pic_chunks = [pics[i : i + 10] for i in range(0, len(pics), 10)]
    vid_chunks = [vids[i : i + 10] for i in range(0, len(vids), 10)]

    try:
        for pic_chunk in pic_chunks:
            if pic_chunk:
                await message.reply_media_group(pic_chunk, quote=True)

        for vid_chunk in vid_chunks:
            if vid_chunk:
                await message.reply_media_group(vid_chunk, quote=True)

    except Exception as e:
        await message.reply(f"❌ Error: {str(e)[:200]}", quote=True)
    finally:
        for file_path in video_files:
            cleanup_file(file_path)

async def download_as_ytdlp(client: Client, message: Message, post_url: str):
    """Download video using yt-dlp"""

    # FIX 1: Use a unique per-request temp directory so concurrent downloads
    # never see each other's files in the same folder.
    request_dir = tempfile.mkdtemp()

    output_template = os.path.join(request_dir, "%(title)s.%(ext)s")

    # FIX 2: Use asyncio.create_subprocess_exec instead of blocking
    # subprocess.Popen so the event loop stays free for other requests.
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
        # Clean up the empty temp dir
        try:
            os.rmdir(request_dir)
        except OSError:
            pass
        return

    # Find the downloaded video file inside this request's private directory
    video_files = [
        f for f in os.listdir(request_dir)
        if f.endswith(('.mp4', '.mkv', '.webm', '.mov'))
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
        # Remove the now-empty per-request directory
        try:
            os.rmdir(request_dir)
        except OSError:
            pass
