import os
import io
import re
import uuid
import json
import time
import asyncio
import tempfile
import httpx
import subprocess

# Character set for base conversion
CHARS_X = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ+/"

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
            print(f"Retry {attempt}/{retries}: {e}")
            await asyncio.sleep(sleep)


def download_content(url: str, *, retries: int = 3, sleep: float = 1) -> bytes:
    """Download content from a URL and return bytes. Retries on network errors."""
    print(f"Downloading: {url}")
    for attempt in range(1, retries + 1):
        try:
            r = httpx.get(url, headers=_HEADERS, timeout=30, follow_redirects=True)
            r.raise_for_status()
            return r.content
        except httpx.HTTPError as e:
            if attempt == retries:
                raise
            print(f"Retry {attempt}/{retries} after error: {e}")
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


def get_video_metadata(video_path: str):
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


def decode_string_x(d: str, e: int, f: int) -> str:
    base_chars, target_chars = CHARS_X[:e], CHARS_X[:f]
    val = sum(
        base_chars.find(c) * (e**i)
        for i, c in enumerate(d[::-1])
        if base_chars.find(c) != -1
    )
    res = ""
    while val > 0:
        res = target_chars[val % f] + res
        val //= f
    return res or "0"


def decode_x(
    encoded_string: str, base: int, alphabet: str, shift: int, offset: int, length: int
) -> str:
    decoded = []
    for segment in encoded_string.split(alphabet[offset]):
        for j, char in enumerate(alphabet):
            segment = segment.replace(char, str(j))
        val = decode_string_x(segment, offset, 10)
        if val.isdigit():
            code = int(val) - shift
            if 0 <= code <= 0x10FFFF:
                decoded.append(chr(code))
    return "".join(decoded)


def extract_js_args(input_text: str):
    m = re.search(
        r'decodeURIComponent\(escape\(r\)\)\}\("([^"]*)",(\d+),"([^"]*)",(\d+),(\d+),(\d+)\)',
        input_text,
    )
    if m:
        try:
            return (
                m.group(1),
                int(m.group(2)),
                m.group(3),
                int(m.group(4)),
                int(m.group(5)),
                int(m.group(6)),
            )
        except ValueError:
            pass
    return None, None, None, None, None, None
