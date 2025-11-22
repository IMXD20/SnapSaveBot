import re
import time
from pyrogram import Client, filters
from pyrogram.types import (
    Message,
    InlineQuery,
    InlineQueryResultVideo,
    InlineQueryResultPhoto,
    InlineQueryResultArticle,
    InputTextMessageContent,
)

from extractors.instagram import snap_save_handler
from extractors.tiktok import snap_tik_handler, get_tiktok_data, get_ytdlp_info

# Rate limiting - track user requests
rate_limit_dict = {}  # {user_id: [(timestamp1), (timestamp2), ...]}
MAX_REQUESTS_PER_MINUTE = 6

app = Client(
    "my_bot",
    api_id=0,
    api_hash="REDACTED_API_HASH",
    bot_token="REDACTED_BOT_TOKEN",
)


@app.on_message(filters.regex(r"instagram\.com/") & filters.text & filters.private)
async def handle_instagram_url(client: Client, message: Message):
    """Handle any message containing Instagram URLs"""
    if not check_rate_limit(message.from_user.id):
        await message.reply(
            "⏰ Rate limit exceeded. Please wait a minute before sending more requests.",
            quote=True,
        )
        return

    instagram_urls = re.findall(
        r"https?://(?:www\.)?instagram\.com/[^\s]+", message.text
    )

    if instagram_urls:
        await snap_save_handler(client, message, instagram_urls[0])


@app.on_message(filters.regex(r"tiktok\.com/") & filters.text & filters.private)
async def handle_tiktok_url(client: Client, message: Message):
    """Handle any message containing TikTok URLs"""
    if not check_rate_limit(message.from_user.id):
        await message.reply(
            "⏰ Rate limit exceeded. Please wait a minute before sending more requests.",
            quote=True,
        )
        return

    tiktok_urls = re.findall(r"https?://.+?tiktok\.com/[^\s]+", message.text)

    if tiktok_urls:
        await snap_tik_handler(client, message, tiktok_urls[0])


@app.on_inline_query()
async def handle_inline_query(client: Client, inline_query: InlineQuery):
    """Handle inline queries for Instagram and TikTok URLs"""
    query = inline_query.query.strip()

    if not query:
        return

    results = []

    # Check for TikTok URL
    if re.search(r"tiktok\.com/", query):
        data = await get_tiktok_data(query)
        
        if "error" in data:
            results.append(
                InlineQueryResultArticle(
                    title="❌ Error",
                    input_message_content=InputTextMessageContent(data["error"]),
                    description="Failed to fetch TikTok media",
                )
            )
        elif data.get("type") == "ytdlp":
            # Get video info using yt-dlp for inline mode
            ytdlp_info = await get_ytdlp_info(data["url"])
            
            if "error" in ytdlp_info:
                results.append(
                    InlineQueryResultArticle(
                        title="❌ Error",
                        input_message_content=InputTextMessageContent(ytdlp_info["error"]),
                        description="Failed to fetch video info",
                    )
                )
            else:
                results.append(
                    InlineQueryResultVideo(
                        video_url=ytdlp_info["url"],
                        mime_type="video/mp4",
                        thumb_url=ytdlp_info.get("thumbnail", ytdlp_info["url"]),
                        title=ytdlp_info.get("title", "TikTok Video"),
                        description=f"Duration: {ytdlp_info.get('duration', 'Unknown')}s",
                        caption=ytdlp_info.get("title"),
                    )
                )
        elif data.get("type") == "album":
            for i, media in enumerate(data["urls"]):
                results.append(
                    InlineQueryResultPhoto(
                        photo_url=media,
                        thumb_url=media,
                        title=f"📸 TikTok Photo {i+1}",
                        caption=data.get("caption"),
                    )
                )
        elif data.get("type") == "video":
            results.append(
                InlineQueryResultVideo(
                    video_url=data["url"],
                    mime_type="video/mp4",
                    thumb_url=data["url"],
                    title="🎬 TikTok Video",
                    caption=data.get("caption"),
                )
            )

    if results:
        await inline_query.answer(results, cache_time=0)


def check_rate_limit(user_id: int) -> bool:
    """Check if a user has exceeded their rate limit
    Returns True if user is allowed to make a request, False otherwise"""
    current_time = time.time()

    if user_id not in rate_limit_dict:
        rate_limit_dict[user_id] = [current_time]
        return True

    # Filter out timestamps older than 1 minute
    recent_requests = [t for t in rate_limit_dict[user_id] if t > current_time - 60]
    rate_limit_dict[user_id] = recent_requests

    # Check if user is within limits
    if len(recent_requests) < MAX_REQUESTS_PER_MINUTE:
        rate_limit_dict[user_id].append(current_time)
        return True

    return False


if __name__ == "__main__":
    print("🤖 Bot is running...")
    app.run()
