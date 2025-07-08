import re
import io
import os
import math
import uuid
import subprocess
import tempfile
import requests
import time
from pyrogram import Client, filters
from pyrogram.types import Message, InputMediaPhoto, InputMediaVideo

# Rate limiting - track user requests
rate_limit_dict = {}  # {user_id: [(timestamp1), (timestamp2), ...]}
MAX_REQUESTS_PER_MINUTE = 6  # Adjust this as needed

app = Client(
    "my_bot",
    api_id=0,
    api_hash="REDACTED_API_HASH",
    bot_token="REDACTED_BOT_TOKEN"
)

# Character set for base conversion
CHARS_X = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ+/"

def generate_random_filename(ext: str) -> str:
    """Generate a random filename with the given extension"""
    return f"{uuid.uuid4().hex}.{ext}"

def url_to_io_file(url: str, ext: str) -> io.BytesIO:
    """Download content from a URL and return it as an in-memory file (for images)."""
    print(url)
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    f = io.BytesIO(response.content)
    f.name = generate_random_filename(ext)
    return f

def url_to_disk_file(url: str, ext: str) -> str:
    """Download content from a URL and save it to disk (for videos)."""
    print(url)
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    
    # Create temporary directory if it doesn't exist
    temp_dir = tempfile.gettempdir()
    filename = generate_random_filename(ext)
    filepath = os.path.join(temp_dir, filename)
    
    with open(filepath, 'wb') as f:
        f.write(response.content)
    
    return filepath

def get_video_metadata(video_path: str):
    """Extract video metadata using ffmpeg"""
    try:
        # Get video duration, width, height
        cmd = [
            'ffprobe', '-v', 'quiet', '-print_format', 'json', '-show_format', '-show_streams',
            video_path
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        
        import json
        data = json.loads(result.stdout)
        
        video_stream = None
        for stream in data['streams']:
            if stream['codec_type'] == 'video':
                video_stream = stream
                break
        
        if not video_stream:
            return None, None, None, None
        
        duration = float(data['format'].get('duration', 0))
        width = int(video_stream.get('width', 0))
        height = int(video_stream.get('height', 0))
        
        # Generate thumbnail (middle frame)
        thumbnail_path = generate_random_filename('jpg')
        thumbnail_full_path = os.path.join(tempfile.gettempdir(), thumbnail_path)
        
        middle_time = duration / 2
        cmd = [
            'ffmpeg', '-i', video_path, '-ss', str(middle_time), '-vframes', '1',
            '-y', thumbnail_full_path
        ]
        subprocess.run(cmd, capture_output=True, check=True)
        
        return thumbnail_full_path, int(duration), width, height
        
    except (subprocess.CalledProcessError, json.JSONDecodeError, KeyError, ValueError):
        return None, None, None, None

def cleanup_file(filepath: str):
    """Clean up a file from disk"""
    try:
        if os.path.exists(filepath):
            os.remove(filepath)
    except OSError:
        pass

def decode_string_x(d: str, e: int, f: int) -> str:
    """Decode string from base e to base f"""
    base_chars = CHARS_X[:e]
    target_chars = CHARS_X[:f]
    
    reversed_string = 0
    for i, char in enumerate(d[::-1]):
        index = base_chars.find(char)
        if index != -1:
            reversed_string += index * int(math.pow(e, i))
    
    result = ""
    while reversed_string > 0:
        result = target_chars[reversed_string % f] + result
        reversed_string //= f
    
    return result if result else "0"

def decode_x(encoded_string: str, base: int, alphabet: str, shift: int, offset: int, length: int) -> str:
    """Decode the encoded string using the provided parameters"""
    decoded = []
    i = 0
    
    while i < len(encoded_string):
        segment = ""
        
        while i < len(encoded_string) and encoded_string[i] != alphabet[offset]:
            segment += encoded_string[i]
            i += 1
        i += 1
        
        for j, char in enumerate(alphabet):
            segment = segment.replace(char, str(j))
        
        decoded_char_code = decode_string_x(segment, offset, 10)
        if decoded_char_code.isdigit():
            decoded_value = int(decoded_char_code)
            decoded.append(chr(decoded_value - shift))
    
    return ''.join(decoded)

def extract_js_args(input_text: str):
    """Extract JavaScript function arguments from the response"""
    pattern = r'decodeURIComponent\(escape\(r\)\)\}\("([^"]*)",(\d+),"([^"]*)",(\d+),(\d+),(\d+)\)'
    
    match = re.search(pattern, input_text)
    if not match or len(match.groups()) != 6:
        return None, None, None, None, None, None
    
    try:
        return (
            match.group(1),
            int(match.group(2)),
            match.group(3),
            int(match.group(4)),
            int(match.group(5)),
            int(match.group(6))
        )
    except ValueError:
        return None, None, None, None, None, None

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
            timeout=30
        )
        response.raise_for_status()
        
    except requests.RequestException:
        await message.reply("Failed to fetch the URL")
        return
    
    encoded_string, base, alphabet, shift, offset, length = extract_js_args(response.text)
    
    if not all([encoded_string, base, alphabet, shift is not None, offset is not None, length is not None]):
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
            video_files.append(video_path)
            
            thumbnail_path, duration, width, height = get_video_metadata(video_path)
            
            video_media = InputMediaVideo(
                video_path,
                thumb=thumbnail_path,
                duration=duration,
                width=width,
                height=height
            )
            vids.append(video_media)
            
            # Add thumbnail to cleanup list if it exists
            if thumbnail_path:
                video_files.append(thumbnail_path)

    # Split media into chunks of 10 items (Telegram's limit for media groups)
    pic_chunks = [pics[i:i+10] for i in range(0, len(pics), 10)]
    vid_chunks = [vids[i:i+10] for i in range(0, len(vids), 10)]
    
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

@app.on_message(filters.regex(r'instagram\.com/') & filters.text & filters.private)
async def handle_instagram_url(client: Client, message: Message):
    """Handle any message containing Instagram URLs"""
    # Check rate limit
    if not check_rate_limit(message.from_user.id):
        await message.reply("Rate limit exceeded. Please wait a minute before sending more requests.", quote=True)
        return
    
    # Find all Instagram URLs in the message
    instagram_urls = re.findall(r'https?://(?:www\.)?instagram\.com/[^\s]+', message.text)
    
    if not instagram_urls:
        return
    
    # Process the first Instagram URL found
    await snap_save_handler(client, message, instagram_urls[0])

async def snap_tik_handler(client: Client, message: Message, post_url: str):
    print(post_url)
    """Handle SnapTik for downloading TikTok media"""
    headers = {
        "accept": "*/*",
        "accept-language": "en-US,en;q=0.9",
        "origin": "https://snaptik.app",
        "referer": "https://snaptik.app/",
        "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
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
        data={"url": post_url, "lang": "en2","token": token.group(1)},
        headers=headers,
        timeout=30
    )
    req.raise_for_status()

    encoded_string, base, alphabet, shift, offset, length = extract_js_args(req.text)
    
    if not all([encoded_string, base, alphabet, shift is not None, offset is not None, length is not None]):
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
            media_chunks = [sendable[i:i+10] for i in range(0, len(sendable), 10)]
            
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
                    quote=True
                )
            else:
                await message.reply("No video found in the response", quote=True)
    finally:
        # Clean up files
        for file_path in files_to_cleanup:
            cleanup_file(file_path)

@app.on_message(filters.regex(r'tiktok\.com/') & filters.text & filters.private)
async def handle_tiktok_url(client: Client, message: Message):
    """Handle any message containing TikTok URLs"""
    # Check rate limit
    if not check_rate_limit(message.from_user.id):
        await message.reply("Rate limit exceeded. Please wait a minute before sending more requests.", quote=True)
        return
    
    # Find all TikTok URLs in the message
    tiktok_urls = re.findall(r'https?://.+?tiktok\.com/[^\s]+', message.text)
    
    if not tiktok_urls:
        return
    
    # Process the first TikTok URL found
    await snap_tik_handler(client, message, tiktok_urls[0])

def check_rate_limit(user_id: int) -> bool:
    """Check if a user has exceeded their rate limit
    Returns True if user is allowed to make a request, False otherwise"""
    current_time = time.time()
    
    if user_id not in rate_limit_dict:
        rate_limit_dict[user_id] = [current_time]
        return True
    
    # Filter out timestamps older than 1 minute
    recent_requests = [t for t in rate_limit_dict[user_id] if t > current_time - 60]
    
    # Update the user's request timestamps
    rate_limit_dict[user_id] = recent_requests
    
    # Check if user is within limits
    if len(recent_requests) < MAX_REQUESTS_PER_MINUTE:
        rate_limit_dict[user_id].append(current_time)
        return True
    
    return False

print("Bot is running...")
app.run()
