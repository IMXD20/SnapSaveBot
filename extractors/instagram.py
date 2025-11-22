import re
import os
import requests
from pyrogram import Client
from pyrogram.types import Message, InputMediaPhoto, InputMediaVideo

from .utils import (
    url_to_io_file,
    url_to_disk_file,
    get_video_metadata,
    cleanup_file,
    decode_x,
    extract_js_args,
) 


async def get_instagram_data(post_url: str) -> dict:
    """
    Extract Instagram media data from a URL.
    Returns a dict with 'error' key on failure, or 'results' key with list of media items.
    """
    headers = {
        "accept": "*/*",
        "accept-language": "en-US,en;q=0.9",
        "origin": "https://snapsave.app",
        "referer": "https://snapsave.app/",
        "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    }

    form_data = {"url": post_url}

    try:
        response = requests.post(
            "https://snapsave.app/action.php?lang=en",
            data=form_data,
            headers=headers,
            timeout=30,
        )
        response.raise_for_status()

    except requests.RequestException as e:
        return {"error": f"❌ Network error: {str(e)[:100]}"}

    encoded_string, base, alphabet, shift, offset, length = extract_js_args(
        response.text
    )

    if not all([encoded_string, base, alphabet, shift is not None, offset is not None, length is not None]):
        return {"error": "❌ Failed to extract media info"}

    result = decode_x(encoded_string, base, alphabet, shift, offset, length)

    if not result:
        return {"error": "❌ Failed to decode media info"}

    regex = r'class=\\"icon icon-dl(image|video)\\">.*?<a[^>]+href=\\"([^"]+)\\"'
    medias = re.findall(regex, result)
    
    if not medias:
        return {"error": "❌ No media found in the post"}

    return {"results": medias}


async def snap_save_handler(client: Client, message: Message, post_url: str):
    """Handle SnapSave for downloading Instagram media"""
    data = await get_instagram_data(post_url)
    
    if "error" in data:
        await message.reply(data["error"], quote=True)
        return

    medias = data["results"]
    pics = []
    vids = []
    video_files = []

    for med in medias:
        if med[0] == "image":
            pics.append(InputMediaPhoto(url_to_io_file(med[1], "jpg")))
        elif med[0] == "video":
            video_path = url_to_disk_file(med[1], "mp4")
            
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
