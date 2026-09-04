import base64
import json
import re

import httpx

from .utils import decode_x, extract_js_args, _req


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

    try:
        async with httpx.AsyncClient() as client:
            response = await _req(
                client,
                "POST",
                "https://snapsave.app/action.php?lang=en",
                data={"url": post_url},
                headers=headers,
                timeout=30,
                follow_redirects=True,
            )
    except httpx.HTTPError as e:
        return {"error": f"❌ Network error: {str(e)[:100]}"}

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
        return {"error": "❌ Failed to extract media info"}

    result = decode_x(encoded_string, base, alphabet, shift, offset, length)

    if not result:
        return {"error": "❌ Failed to decode media info"}

    if "Unable to connect to Instagram server" in result or "error_api_get_instagram" in result:
        return {"error": "❌ Instagram is unreachable from the download server. The post may be private, deleted, or temporarily unavailable."}

    # <img src=\"https://d.rapidcdn.app/thumb?token=eyJ0...bniuI\" alt=\"Download Instagram SnapX\">
    thumbnail_match = re.search(
        r'src=\\"(.+?)\\" alt=\\"Download Instagram SnapX\\"', result
    )
    thumbnail = (
        thumbnail_match.group(1)
        if thumbnail_match
        else "https://placehold.co/300x400?text=No+Thumbnail"
    )

    regex = r'class=\\"icon icon-dl(image|video)\\">.*?<a[^>]+href=\\"([^"]+)\\"'
    medias = re.findall(regex, result)

    if not medias:
        return {"error": "❌ No media found in the post"}

    formatted_results = []
    for media_type, url in medias:
        cleaned_url = url.replace("\\", "")
        try:
            token_param = cleaned_url.split("token=", 1)[1].split("&", 1)[0]
            token_parts = token_param.split(".")
            if len(token_parts) < 2:
                raise ValueError("Invalid JWT format")
            jwt_body = token_parts[1]
            padded_body = jwt_body + "=" * (-len(jwt_body) % 4)
            json_body = base64.urlsafe_b64decode(padded_body).decode("utf-8")
            parsed = json.loads(json_body)
            final_url = parsed.get("url")
            if not final_url:
                raise ValueError("Missing url in token payload")
        except Exception:
            final_url = cleaned_url

        formatted_results.append(
            {
                "type": media_type,
                "url": final_url,
                "caption": "",
                "thumbnail": thumbnail if media_type == "video" else final_url,
            }
        )

    return {"results": formatted_results}
