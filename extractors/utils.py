import os
import io
import re
import time
import uuid
import math
import json
import tempfile
import requests
import subprocess
 
# Character set for base conversion
CHARS_X = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ+/"


def generate_random_filename(ext: str) -> str:
    """Generate a random filename with the given extension"""
    return f"{uuid.uuid4().hex}.{ext}"


def download_content(url: str) -> bytes:
    """Download content from a URL and return bytes."""
    print(f"Downloading: {url}")
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
    }
    response = requests.get(url, headers=headers, timeout=30)
    response.raise_for_status()
    return response.content


def url_to_io_file(url: str, ext: str) -> io.BytesIO:
    """Download content from a URL and return it as an in-memory file (for images)."""
    content = download_content(url)
    f = io.BytesIO(content)
    f.name = generate_random_filename(ext)
    return f


def url_to_disk_file(url: str, ext: str) -> str:
    """Download content from a URL and save it to disk (for videos)."""
    content = download_content(url)

    # Create temporary directory if it doesn't exist
    temp_dir = tempfile.gettempdir()
    filename = generate_random_filename(ext)
    filepath = os.path.join(temp_dir, filename)

    with open(filepath, "wb") as f:
        f.write(content)

    return filepath


def get_video_metadata(video_path: str):
    """Extract video metadata using ffmpeg"""
    try:
        # Get video duration, width, height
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

        video_stream = None
        for stream in data["streams"]:
            if stream["codec_type"] == "video":
                video_stream = stream
                break

        if not video_stream:
            return None, None, None, None

        duration = float(data["format"].get("duration", 0))
        width = int(video_stream.get("width", 0))
        height = int(video_stream.get("height", 0))

        # Generate thumbnail (middle frame)
        thumbnail_path = generate_random_filename("jpg")
        thumbnail_full_path = os.path.join(tempfile.gettempdir(), thumbnail_path)

        middle_time = duration / 2
        cmd = [
            "ffmpeg",
            "-i",
            video_path,
            "-ss",
            str(middle_time),
            "-vframes",
            "1",
            "-y",
            thumbnail_full_path,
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


def decode_x(
    encoded_string: str, base: int, alphabet: str, shift: int, offset: int, length: int
) -> str:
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

    return "".join(decoded)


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
            int(match.group(6)),
        )
    except ValueError:
        return None, None, None, None, None, None
