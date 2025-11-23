import re
import os
import json
import tempfile
import subprocess
import requests
from pyrogram import Client
from pyrogram.types import Message, InputMediaPhoto

from .utils import (
    extract_js_args,
    decode_x,
    url_to_io_file,
    url_to_disk_file,
    get_video_metadata,
    cleanup_file,
)


def __is_ytdlp(post_url: str) -> bool:
    """Determine if the URL requires yt-dlp"""
    try:
        r = requests.head(post_url, timeout=10)
        loc = r.headers.get("location")
        if loc and len(loc.split("/")) > 4:
            return loc.split("/")[4] == "video"
    except requests.RequestException:
        pass
    return False


async def get_ytdlp_info(post_url: str) -> dict:
    """Get video info using yt-dlp without downloading (for inline queries)"""
    try:
        ps = subprocess.Popen(
            [
                "yt-dlp",
                "--no-warnings",
                "--no-check-certificate",
                "--dump-json",
                post_url,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        stdout, stderr = ps.communicate()
        
        if ps.returncode != 0:
            return {"error": f"Failed to get video info: {stderr.decode()[:100]}"}
        
        info = json.loads(stdout.decode())
        
        return {
            "url": info.get("url"),
            "title": info.get("title"),
            "thumbnail": info.get("thumbnail"),
            "duration": info.get("duration"),
            "width": info.get("width"),
            "height": info.get("height"),
        }
    except (json.JSONDecodeError, subprocess.SubprocessError, Exception) as e:
        return {"error": f"Failed to parse video info: {str(e)[:100]}"}


async def download_as_ytdlp(client: Client, message: Message, post_url: str):
    """Download video using yt-dlp"""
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
        await message.reply(
            f"❌ yt-dlp failed: `{stderr.decode()[:200]}`", quote=True
        )
        return

    # Find the downloaded video file
    video_files = [
        f for f in os.listdir(temp_dir)
        if f.endswith(('.mp4', '.mkv', '.webm', '.mov'))
    ]
    
    if not video_files:
        await message.reply("❌ No video file found after download.", quote=True)
        return

    video_path = os.path.join(temp_dir, video_files[0])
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


async def get_tiktok_data(post_url: str, hq_video: bool = True) -> dict:
    """
    Extract TikTok media data from a URL.
    Returns a dict with 'error' key on failure, or media info on success.
    """
    if __is_ytdlp(post_url) and hq_video:
        return {"type": "ytdlp", "url": post_url}

    headers = {
        "accept": "*/*",
        "accept-language": "en-US,en;q=0.9",
        "origin": "https://snaptik.app",
        "referer": "https://snaptik.app/",
        "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    }

    try:
        req = requests.get("https://snaptik.app/en2", headers=headers, timeout=30)
        token = re.search(r'name="token" value="([^"]+)"', req.text)
        
        if not token:
            return {"error": "❌ Failed to retrieve token from SnapTik"}

        req = requests.post(
            "https://snaptik.app/abc2.php",
            data={"url": post_url, "lang": "en2", "token": token.group(1)},
            headers=headers,
            timeout=30,
        )
        req.raise_for_status()

    except requests.RequestException as e:
        return {"error": f"❌ Network error: {str(e)[:100]}"}

    encoded_string, base, alphabet, shift, offset, length = extract_js_args(req.text)

    if not all([encoded_string, base, alphabet, shift is not None, offset is not None, length is not None]):
        return {"error": "❌ Failed to extract video info"}

    result = decode_x(encoded_string, base, alphabet, shift, offset, length)

    if not result:
        return {"error": "❌ Failed to decode video info"}

    # Extract caption
    caption_match = re.search(r'<div class=\\"video-title\\">(.+?)</div>', result)
    caption = caption_match.group(1) if caption_match else None

    is_album = 'alt=\\"Photo\\"' in result

    if is_album:
        medias = re.findall(r'alt=\\"Photo\\".+?a href=\\"(.+?)\\"', result)
        if not medias:
            return {"error": "❌ No media found in album"}
        return {"type": "album", "urls": medias, "caption": caption}
    else:
        vid_url = re.search(r'data-backup=\\"(.+?)\\"', result)
        if vid_url:
            return {"type": "video", "url": vid_url.group(1), "caption": caption}
        else:
            return {"error": "❌ No video found in response"}


async def snap_tik_handler(client: Client, message: Message, post_url: str):
    """Handle SnapTik for downloading TikTok media"""
    data = await get_tiktok_data(post_url)

    if "error" in data:
        await message.reply(data["error"], quote=True)
        return

    if data.get("type") == "ytdlp":
        await download_as_ytdlp(client, message, post_url)
        return

    sendable = []
    files_to_cleanup = []

    try:
        if data["type"] == "album":
            for media in data["urls"]:
                sendable.append(InputMediaPhoto(url_to_io_file(media, "jpg")))
            
            if data.get("caption"):
                sendable[0].caption = data["caption"]
            
            # Split media into chunks of 10 items
            media_chunks = [sendable[i : i + 10] for i in range(0, len(sendable), 10)]

            for chunk in media_chunks:
                await message.reply_media_group(chunk, quote=True)
                
        elif data["type"] == "video":
            video_path = url_to_disk_file(data["url"], "mp4")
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
                caption=data.get("caption"),
                quote=True,
            )
    except Exception as e:
        await message.reply(f"❌ Error: {str(e)[:200]}", quote=True)
    finally:
        for file_path in files_to_cleanup:
            cleanup_file(file_path)
