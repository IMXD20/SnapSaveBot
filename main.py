import re
import time
import logging

from pyrogram import Client, filters
from pyrogram.types import (
    Message,
    CallbackQuery,
    InlineQuery,
    ChosenInlineResult,
    InlineQueryResultArticle,
    InputTextMessageContent,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    InputMediaPhoto,
    InputMediaVideo,
)

from log_config import setup_logging
from extractors.onegrab import get_media_data
from extractors.tiktok import is_slideshow
from extractors.utils import cleanup_file
from bot_utils import (
    handle_media_download,
    download_as_ytdlp,
    build_inline_video,
    build_inline_photo,
)

setup_logging()
log = logging.getLogger("snapsave")

MAX_REQUESTS_PER_MINUTE = 6
MAX_TRACKED_USERS = 500

URL_REGEX = r"https?://[^\s]*(?:instagram\.com|tiktok\.com)/[^\s]+"

rate_limit_dict: dict[int, list[float]] = {}

# Telegram only returns inline_message_id for results that carry an inline
# keyboard; the placeholder needs one, and the empty one strips it afterwards.
PLACEHOLDER_KEYBOARD = InlineKeyboardMarkup(
    [[InlineKeyboardButton("⏳ Downloading…", callback_data="inline_placeholder")]]
)
EMPTY_KEYBOARD = InlineKeyboardMarkup([])

app = Client(
    "my_bot",
    api_id=0,
    api_hash="REDACTED_API_HASH",
    bot_token="REDACTED_BOT_TOKEN",
)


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


def first_url(text: str) -> str | None:
    urls = re.findall(URL_REGEX, text or "")
    return urls[0] if urls else None


# ---------------------------------------------------------------------------
# Message mode
# ---------------------------------------------------------------------------
@app.on_message(filters.regex(URL_REGEX) & filters.text & filters.private)
async def handle_url(client: Client, message: Message):
    """Download media from any Instagram or TikTok URL."""
    user_id = message.from_user.id

    if not check_rate_limit(user_id):
        await message.reply(
            "⏰ Rate limit exceeded. Please wait a minute before sending more requests.",
            quote=True,
        )
        return

    url = first_url(message.text)
    if not url:
        return

    log.info("msg  user=%s url=%s", user_id, url)

    # TikTok videos: yt-dlp. TikTok albums and all Instagram: onegrab API.
    if "tiktok.com/" in url and not await is_slideshow(url):
        if await download_as_ytdlp(client, message, url):
            return
        # yt-dlp failed — fall through and let the API try

    status = await message.reply_text("⏳ Downloading...", quote=True)
    try:
        data = await get_media_data(url)
    except Exception as e:
        log.exception("extract failed user=%s url=%s", user_id, url)
        await message.reply(f"❌ Error: {str(e)[:200]}", quote=True)
        return
    finally:
        await status.delete()

    if "error" in data:
        await message.reply(data["error"], quote=True)
        return

    await handle_media_download(client, message, data["results"])


# ---------------------------------------------------------------------------
# Inline mode
# ---------------------------------------------------------------------------
@app.on_inline_query()
async def handle_inline_query(client: Client, inline_query: InlineQuery):
    """Always answer, otherwise Telegram shows a spinner forever."""
    url = first_url(inline_query.query)

    if not url:
        await inline_query.answer([], cache_time=0, is_personal=True)
        return

    platform = "Instagram" if "instagram.com/" in url else "TikTok"

    await inline_query.answer(
        [
            InlineQueryResultArticle(
                title=f"⬇️ Download {platform} media",
                description=url,
                input_message_content=InputTextMessageContent("⏳ Downloading…"),
                # Telegram only hands out inline_message_id when the chosen
                # result carries an inline keyboard, so this is mandatory.
                reply_markup=PLACEHOLDER_KEYBOARD,
            )
        ],
        cache_time=0,
        is_personal=True,
    )


@app.on_callback_query(filters.regex("^inline_placeholder$"))
async def handle_placeholder_click(client: Client, query: CallbackQuery):
    """Swallow taps on the transient placeholder button."""
    await query.answer("⏳ Downloading…")


@app.on_chosen_inline_result()
async def handle_chosen_inline_result(client: Client, chosen_result: ChosenInlineResult):
    """Replace the placeholder with the actual media once extraction finishes."""
    message_id = chosen_result.inline_message_id
    user_id = chosen_result.from_user.id
    url = first_url(chosen_result.query)

    if not message_id:
        log.warning("inline no message_id user=%s url=%s", user_id, url)
        return

    async def edit_text(text: str) -> None:
        try:
            await client.edit_inline_text(
                message_id, text=text, reply_markup=EMPTY_KEYBOARD
            )
        except Exception as e:
            log.warning("inline edit_text failed: %s", str(e)[:120])

    if not url:
        return await edit_text("❌ Send an Instagram or TikTok link.")

    if not check_rate_limit(user_id):
        return await edit_text("⏰ Rate limit exceeded. Try again in a minute.")

    log.info("inline user=%s url=%s", user_id, url)

    temp_files: list[str] = []
    try:
        data = await get_media_data(url)
        if "error" in data:
            return await edit_text(data["error"])

        results = data["results"]
        first = results[0]
        caption = first.get("caption") or ""

        if first["type"] == "video":
            path, thumb, duration, width, height = await build_inline_video(first)
            temp_files += [path] + ([thumb] if thumb else [])
            media = InputMediaVideo(
                path,
                thumb=thumb,
                duration=duration,
                width=width,
                height=height,
                caption=caption,
                supports_streaming=True,
            )
        else:
            path, files = await build_inline_photo(results)
            temp_files += files
            media = InputMediaPhoto(path, caption=caption)

        # Empty keyboard removes the placeholder button.
        await client.edit_inline_media(
            message_id, media=media, reply_markup=EMPTY_KEYBOARD
        )
    except Exception as e:
        log.exception("inline failed user=%s url=%s", user_id, url)
        await edit_text(f"❌ Something went wrong: {str(e)[:150]}")
    finally:
        for path in temp_files:
            cleanup_file(path)


if __name__ == "__main__":
    log.info("bot starting")
    app.run()
