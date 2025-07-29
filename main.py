import re
import time
from pyrogram import Client, filters
from pyrogram.types import Message

from extractors.instagram import snap_save_handler
from extractors.tiktok import snap_tik_handler  

# Rate limiting - track user requests
rate_limit_dict = {}  # {user_id: [(timestamp1), (timestamp2), ...]}
MAX_REQUESTS_PER_MINUTE = 6  # Adjust this as needed

app = Client(
    "my_bot",
    api_id=0,
    api_hash="REDACTED_API_HASH",
    bot_token="REDACTED_BOT_TOKEN",
)


@app.on_message(filters.regex(r"instagram\.com/") & filters.text & filters.private)
async def handle_instagram_url(client: Client, message: Message):
    """Handle any message containing Instagram URLs"""
    # Check rate limit
    if not check_rate_limit(message.from_user.id):
        await message.reply(
            "Rate limit exceeded. Please wait a minute before sending more requests.",
            quote=True,
        )
        return

    # Find all Instagram URLs in the message
    instagram_urls = re.findall(
        r"https?://(?:www\.)?instagram\.com/[^\s]+", message.text
    )

    if not instagram_urls:
        return

    # Process the first Instagram URL found
    await snap_save_handler(client, message, instagram_urls[0])


@app.on_message(filters.regex(r"tiktok\.com/") & filters.text & filters.private)
async def handle_tiktok_url(client: Client, message: Message):
    """Handle any message containing TikTok URLs"""
    # Check rate limit
    if not check_rate_limit(message.from_user.id):
        await message.reply(
            "Rate limit exceeded. Please wait a minute before sending more requests.",
            quote=True,
        )
        return

    # Find all TikTok URLs in the message
    tiktok_urls = re.findall(r"https?://.+?tiktok\.com/[^\s]+", message.text)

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
