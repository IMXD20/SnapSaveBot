import re
import json
import subprocess
import requests
from .utils import extract_js_args, decode_x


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


async def get_tiktok_data(post_url: str, hq_video: bool = True) -> dict:
    """
    Extract TikTok media data from a URL.
    Returns a dict with 'error' key on failure, or media info on success.
    """
    if __is_ytdlp(post_url) and hq_video:
        return {"results": [{"type": "ytdlp", "url": post_url}]}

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

    metadata_match = re.search(r'getThumbnail\(\s*[\'"](.+?)[\'"]\s*\)', result)
    metadata = requests.get(metadata_match.group(1)).json() if metadata_match else {}
    caption = metadata.get("title", "Tiktok Video")
    thumbnail = metadata.get("thumbnail_url", "https://placehold.co/300x400?text=No+Thumbnail")

    is_album = 'alt=\\"Photo\\"' in result

    if is_album:
        medias = re.findall(r'alt=\\"Photo\\".+?a href=\\"(.+?)\\"', result)
        if not medias:
            return {"error": "❌ No media found in album"}
        
        formatted_results = []
        for media in medias:
            formatted_results.append({
                "type": "image",
                "url": media.replace("\\", ""),
                "caption": caption,
                "thumbnail": media.replace("\\", "")
            })
        return {"results": formatted_results}
    else:
        vid_url = re.search(r'data-backup=\\"(.+?)\\"', result)
        if vid_url:
            return {"results": [{
                "type": "video",
                "url": vid_url.group(1).replace("\\", ""),
                "caption": caption,
                "thumbnail": thumbnail
            }]}
        else:
            return {"error": "❌ No video found in response"}

