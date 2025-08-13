import requests
import re
from pyrogram import Client
from pyrogram.types import Message, InputMediaPhoto, InputMediaVideo
import os

from .utils import (
    url_to_io_file,
    url_to_disk_file,
    get_video_metadata,
    cleanup_file,
    decode_x,
    extract_js_args,
)


async def snap_save_handler(client: Client, message: Message, post_url: str):
    """Handle SnapSave for downloading Instagram media"""
    headers = {
        "accept": "*/*",
        "accept-language": "en-US,en;q=0.9",
        "origin": "https://snapsave.app",
        "referer": "https://snapsave.app/",
        "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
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

    except requests.RequestException:
        await message.reply("Failed to fetch the URL")
        return

    encoded_string, base, alphabet, shift, offset, length = extract_js_args(
        response.text
    )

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

    regex = r'class=\\"icon icon-dl(image|video)\\">.*?<a[^>]+href=\\"([^"]+)\\"'
    medias = re.findall(regex, result)
    if not medias:
        return await message.reply("No media found in the response")

    pics = []
    vids = []
    video_files = []  # Keep track of video files for cleanup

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

            # Add thumbnail to cleanup list if it exists
            if thumbnail_path:
                video_files.append(thumbnail_path)

    # Split media into chunks of 10 items (Telegram's limit for media groups)
    pic_chunks = [pics[i : i + 10] for i in range(0, len(pics), 10)]
    vid_chunks = [vids[i : i + 10] for i in range(0, len(vids), 10)]

    try:
        # Send each chunk of pictures
        for pic_chunk in pic_chunks:
            if pic_chunk:
                await message.reply_media_group(pic_chunk, quote=True)

        # Send each chunk of videos
        for vid_chunk in vid_chunks:
            if vid_chunk:
                await message.reply_media_group(vid_chunk, quote=True)

    except Exception as e:
        await message.reply(str(e), quote=True)
    finally:
        # Clean up video files
        for file_path in video_files:
            cleanup_file(file_path)
