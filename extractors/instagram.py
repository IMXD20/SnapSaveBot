import re
import requests
from .utils import decode_x, extract_js_args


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

    formatted_results = []
    for media_type, url in medias:
        formatted_results.append({
            "type": media_type,
            "url": url.replace("\\", "")
        })

    return {"results": formatted_results}

