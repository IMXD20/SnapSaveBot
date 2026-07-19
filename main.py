import os
import re
import time
import tempfile
from pyrogram import Client, filters
from pyrogram.types import (
    Message,
    InlineQuery,
    CallbackQuery,
    InlineQueryResultArticle,
    InputTextMessageContent,
    ChosenInlineResult,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    InputMediaPhoto,
    InputMediaVideo,
)

from extractors.instagram import get_instagram_data
from extractors.tiktok import get_tiktok_data
from extractors.utils import get_video_metadata, url_to_io_file, url_to_disk_file
from bot_utils import handle_media_download, download_as_ytdlp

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
        data = await get_instagram_data(instagram_urls[0])
        if "error" in data:
            await message.reply(data["error"], quote=True)
        else:
            await handle_media_download(client, message, data["results"])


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
        data = await get_tiktok_data(tiktok_urls[0])
        if "error" in data:
            await message.reply(data["error"], quote=True)
            return
        
        results = data["results"]
        status = await message.reply_text(f"⏳ Downloading via {'yt-dlp' if results and results[0]['type'] == 'ytdlp' else 'snaptik'}...", quote=True)
        
        if results and results[0]["type"] == "ytdlp":
            await download_as_ytdlp(client, message, results[0]["url"])
        else:
            await handle_media_download(client, message, results)
        await status.delete()

@app.on_inline_query()
async def handle_inline_query(client: Client, inline_query: InlineQuery):
    """Handle inline queries for Instagram and TikTok URLs"""
    query = inline_query.query.strip() or ""

    # Check if query contains Instagram or TikTok URL
    has_instagram = re.search(r"instagram\.com/", query)
    has_tiktok = re.search(r"tiktok\.com/", query)
    
    if not has_instagram and not has_tiktok:
        return
    
    # Determine platform for title
    platform = "Instagram" if has_instagram else "TikTok"
    
    await inline_query.answer([
        InlineQueryResultArticle(
            title=f"⏳ Processing {platform}...",
            input_message_content=InputTextMessageContent("Processing your request..."),
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("•••", callback_data="placeholder")
            ]])
        )
    ], cache_time=0)


inline_cache = {}  # {inline_message_id: {current_index: int, sendable: list}}

@app.on_chosen_inline_result()
async def handle_chosen_inline_result(client: Client, chosen_result: ChosenInlineResult):
    query = chosen_result.query.strip()

    async def edit_error(text: str):
        """Helper to edit the inline message to show an error."""
        try:
            await client.edit_inline_text(
                chosen_result.inline_message_id,
                text=text,
                reply_markup=None,
            )
        except Exception:
            pass  # Best-effort; don't raise if the edit itself fails

    try:
        # Determine platform
        is_instagram = re.search(r"instagram\.com/", query)
        is_tiktok = re.search(r"tiktok\.com/", query)

        if is_instagram:
            data = await get_instagram_data(query)
        elif is_tiktok:
            data = await get_tiktok_data(query, hq_video=False)
        else:
            await edit_error("❌ Please provide a valid Instagram or TikTok URL.")
            return

        if "error" in data:
            await edit_error(data["error"])
            return

        results = data["results"]
        if not results:
            await edit_error("❌ No media found.")
            return

        # Check if it's an album (multiple images) or single video
        # Based on new structure: list of dicts with type='image' or 'video'

        first_item = results[0]

        if first_item["type"] == "image":
            # Album logic
            sendable = []
            for i, item in enumerate(results):
                if item["type"] == "image":
                    caption: str = item.get("caption", "") + "\n\n📸 Photo {}/{}".format(i + 1, len(results))
                    sendable.append(InputMediaPhoto(url_to_io_file(item["url"], "jpg"), caption=caption.strip()))

            if not sendable:
                await edit_error("❌ No images found.")
                return

            inline_cache[chosen_result.inline_message_id] = {
                "current_index": 0,
                "sendable": sendable
            }

            await client.edit_inline_media(
                chosen_result.inline_message_id,
                media=sendable[0],
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("◀️ Previous", callback_data=f"prev {chosen_result.inline_message_id}"),
                    InlineKeyboardButton("Next ▶️", callback_data=f"next {chosen_result.inline_message_id}"),
                ]]) if len(sendable) > 1 else None
            )
        elif first_item["type"] == "video":
            video_path = url_to_disk_file(first_item["url"], "mp4")

            # Download thumbnail from URL when available; fall back to ffmpeg
            thumb_url: str | None = first_item.get("thumbnail")
            thumb_path: str | None = None
            if thumb_url:
                try:
                    thumb_io = url_to_io_file(thumb_url, "jpg")
                    fd, thumb_path = tempfile.mkstemp(suffix=".jpg")
                    with os.fdopen(fd, "wb") as _f:
                        _f.write(thumb_io.read())
                except Exception:
                    thumb_path = None

            _, duration, width, height = get_video_metadata(video_path)
            if thumb_path is None:
                thumb_path, duration, width, height = get_video_metadata(video_path)

            try:
                await client.edit_inline_media(
                    chosen_result.inline_message_id,
                    media=InputMediaVideo(
                        media=video_path,
                        thumb=thumb_path,
                        duration=duration,
                        width=width,
                        height=height,
                        caption=first_item.get("caption"),
                    )
                )
            finally:
                os.remove(video_path)
                if thumb_path and os.path.exists(thumb_path):
                    os.remove(thumb_path)
        elif first_item["type"] == "ytdlp":
            await edit_error("❌ yt-dlp not supported in inline mode yet.")

    except Exception as e:
        # Catch-all: any unhandled error edits the message instead of freezing it
        await edit_error(f"❌ Something went wrong: {str(e)[:200]}")


@app.on_callback_query(filters.regex(r"^(next|prev) (.+)$"))
async def handle_pagination_callback(client: Client, callback_query: CallbackQuery):
    action, inline_message_id = callback_query.data.split(" ", 1)

    if inline_message_id not in inline_cache:
        await callback_query.answer("❌ Session expired. Please try again.", show_alert=True)
        return

    cache_entry = inline_cache[inline_message_id]
    current_index = cache_entry["current_index"]
    sendable = cache_entry["sendable"]
    total_items = len(sendable)

    if action == "next":
        new_index = (current_index + 1) % total_items
    else:  # action == "prev"
        new_index = (current_index - 1) % total_items

    cache_entry["current_index"] = new_index

    await client.edit_inline_media(
        inline_message_id,
        media=sendable[new_index],
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("◀️ Previous", callback_data=f"prev {inline_message_id}"),
            InlineKeyboardButton("Next ▶️", callback_data=f"next {inline_message_id}")
        ]])
    )

    await callback_query.answer()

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
