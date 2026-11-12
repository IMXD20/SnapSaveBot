import re
import time
from pyrogram import Client, filters
from pyrogram.types import Message

from extractors.onegrab import get_media_data
from extractors.tiktok import is_slideshow
from bot_utils import handle_media_download, download_as_ytdlp

rate_limit_dict: dict[int, list[float]] = {}
MAX_REQUESTS_PER_MINUTE = 6
MAX_TRACKED_USERS = 500

URL_REGEX = r"https?://[^\s]*(?:instagram\.com|tiktok\.com)/[^\s]+"

app = Client(
    "my_bot",
    api_id=0,
    api_hash="REDACTED_API_HASH",
    bot_token="REDACTED_BOT_TOKEN",
)


@app.on_message(filters.regex(URL_REGEX) & filters.text & filters.private)
async def handle_url(client: Client, message: Message):
    """Download media from any Instagram or TikTok URL."""
    if not check_rate_limit(message.from_user.id):
        await message.reply(
            "⏰ Rate limit exceeded. Please wait a minute before sending more requests.",
            quote=True,
        )
        return

    urls = re.findall(URL_REGEX, message.text)
    if not urls:
        return

    url = urls[0]

    # TikTok videos: yt-dlp. TikTok albums and all Instagram: onegrab API.
    if "tiktok.com/" in url and not await is_slideshow(url):
        if await download_as_ytdlp(client, message, url):
            return
        # yt-dlp failed — fall through and let the API try

    status = await message.reply_text("⏳ Downloading...", quote=True)
    try:
        data = await get_media_data(url)
    finally:
        await status.delete()

    if "error" in data:
        await message.reply(data["error"], quote=True)
        return

    await handle_media_download(client, message, data["results"])


def check_rate_limit(user_id: int) -> bool:
    """True if this request is within the per-user limit."""
    now = time.time()
    recent = [t for t in rate_limit_dict.get(user_id, []) if t > now - 60]

    if len(recent) >= MAX_REQUESTS_PER_MINUTE:
        rate_limit_dict[user_id] = recent
        return False

    rate_limit_dict[user_id] = recent + [now]

    # Drop idle users so the dict cannot grow without bound.
    if len(rate_limit_dict) > MAX_TRACKED_USERS:
        for uid in [u for u, ts in rate_limit_dict.items() if ts[-1] < now - 60]:
            del rate_limit_dict[uid]

    return True


if __name__ == "__main__":
    print("🤖 Bot is running...")
    app.run()
