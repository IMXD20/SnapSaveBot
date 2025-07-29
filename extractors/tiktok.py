import requests
import re
import tempfile
import subprocess
from pyrogram import Client
from pyrogram.types import Message, InputMediaPhoto
import os

from .utils import (
    extract_js_args,
    decode_x,
    url_to_io_file,
    url_to_disk_file,
    get_video_metadata,
    cleanup_file,
)

def __is_ytdlp(post_url: str) -> bool:
    """Determine the media type from the URL"""
    r = requests.head(post_url)

    # https://www.tiktok.com/@/video/7490029638610111750
    loc = r.headers.get("location")
    if loc and len(loc.split("/")) > 4:
        return loc.split("/")[4] == "video"
    else:
        return False
    

async def download_as_ytdlp(client: Client, message: Message, post_url: str):
    temp_dir = tempfile.gettempdir()
    ps = subprocess.Popen(
        [
            "yt-dlp",
            "--no-warnings",
            "--no-check-certificate",
            "-o",
            os.path.join(temp_dir, "%(title)s.%(ext)s"),
            post_url,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    stdout, stderr = ps.communicate()
    if ps.returncode != 0:
        await message.reply(f"yt-dlp failed: `{stderr.decode()}`", quote=True)
        return

    video_files = os.listdir(temp_dir)
    if not video_files:
        await message.reply("No video file found after yt-dlp download.", quote=True)
        return

    for video_file in video_files:
        video_path = os.path.join(temp_dir, video_file)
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

async def snap_tik_handler(client: Client, message: Message, post_url: str):

    if __is_ytdlp(post_url):
        await download_as_ytdlp(client, message, post_url)
        return

    """Handle SnapTik for downloading TikTok media"""
    headers = {
        "accept": "*/*",
        "accept-language": "en-US,en;q=0.9",
        "origin": "https://snaptik.app",
        "referer": "https://snaptik.app/",
        "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    }
    req = requests.get("https://snaptik.app/en2", headers=headers)
    # name="token" value="..."
    token = re.search(r'name="token" value="([^"]+)"', req.text)
    if not token:
        await message.reply("Failed to retrieve token for SnapTik")
        return
    print(token)

    # https://snaptik.app/abc2.php
    req = requests.post(
        "https://snaptik.app/abc2.php",
        data={"url": post_url, "lang": "en2", "token": token.group(1)},
        headers=headers,
        timeout=30,
    )
    req.raise_for_status()

    encoded_string, base, alphabet, shift, offset, length = extract_js_args(req.text)

    if not all(
        [
            encoded_string,
            base,
            alphabet,
            shift is not None,
            offset is not None,
            length is not None,
        ]
    ):
        await message.reply("Failed to extract video info")
        return

    result = decode_x(encoded_string, base, alphabet, shift, offset, length)

    if not result:
        await message.reply("Failed to decode video info")
        return

    is_album = 'alt=\\"Photo\\"' in result
    sendable = []
    files_to_cleanup = []

    # <div class=\"video-title\">250316 ningning aespa</div>
    tt = re.search(r'<div class=\\"video-title\\">(.+?)</div>', result)

    try:
        if is_album:
            # alt=\"Photo\"><div class=\"dl-footer\"><a href=\"...\"
            medias = re.findall(r'alt=\\"Photo\\".+?a href=\\"(.+?)\\"', result)
            if not medias:
                return await message.reply("No media found in the response")
            for media in medias:
                sendable.append(InputMediaPhoto(url_to_io_file(media, "jpg")))
            sendable[0].caption = tt.group(1) if tt else None
            # Split media into chunks of 10 items (Telegram's limit for media groups)
            media_chunks = [sendable[i : i + 10] for i in range(0, len(sendable), 10)]

            # Send each chunk separately
            for chunk in media_chunks:
                await message.reply_media_group(chunk, quote=True)
        else:
            # data-backup=\"...\"
            vid_url = re.search(r'data-backup=\\"(.+?)\\"', result)
            if vid_url:
                video_path = url_to_disk_file(vid_url.group(1), "mp4")
                files_to_cleanup.append(video_path)

                thumbnail_path, duration, width, height = get_video_metadata(video_path)
                if thumbnail_path:
                    files_to_cleanup.append(thumbnail_path)

                await message.reply_video(
                    video_path,
                    thumb=thumbnail_path,
                    duration=duration,
                    width=width,
                    height=height,
                    caption=tt.group(1) if tt else None,
                    quote=True,
                )
            else:
                await message.reply("No video found in the response", quote=True)
    finally:
        # Clean up files
        for file_path in files_to_cleanup:
            cleanup_file(file_path)
