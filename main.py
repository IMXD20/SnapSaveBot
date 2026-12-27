import re
import os
import time
import logging
import asyncio
from urllib.parse import urlsplit

import httpx
from dotenv import load_dotenv

from pyrogram import Client, filters, raw
from pyrogram.types import (
    Message,
    InlineQuery,
    ChosenInlineResult,
    InlineQueryResultArticle,
    InputTextMessageContent,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    InputMediaPhoto,
    InputMediaVideo,
    Photo,
)

from log_config import setup_logging
from extractors.media import get_media_data
from extractors.tiktok import is_slideshow
from extractors.x import POST_URL as X_POST_URL
from extractors.utils import cleanup_file, limit_caption
from bot_utils import (
    handle_media_download,
    download_as_ytdlp,
    build_inline_video,
    build_inline_photo,
)
from extractors.utils import url_to_disk_file

setup_logging()
load_dotenv()
log = logging.getLogger("snapsave")

MAX_REQUESTS_PER_MINUTE = 6
MAX_TRACKED_USERS = 500

URL_REGEX = rf"(?i)(?:https?://(?:[a-z0-9-]+\.)*(?:instagram\.com|tiktok\.com)/[^\s]+|{X_POST_URL})"

rate_limit_dict: dict[int, list[float]] = {}

# Telegram only returns inline_message_id for results that carry an inline
# keyboard. An empty markup is rejected (REPLY_MARKUP_INVALID), so the button
# is a link to the source post and simply stays on the finished message.
def placeholder_keyboard(url: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("🔗 Open post", url=url)]])


def required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Set the {name} environment variable")
    return value


app = Client(
    "my_bot",
    api_id=int(required_env("API_ID")),
    api_hash=required_env("API_HASH"),
    bot_token=required_env("BOT_TOKEN"),
)


async def edit_inline_slideshow(message_id: str, results: list[dict], caption: str, url: str, user_id: int) -> None:
    """Upload photos without sending them, then edit the inline message."""
    token = app.bot_token
    blocks = []
    peer = await app.resolve_peer(user_id)
    async with httpx.AsyncClient(timeout=120) as http:
        for item in results:
            if item.get("type") != "image":
                continue
            path = await asyncio.to_thread(url_to_disk_file, item["url"], "jpg")
            if not path:
                raise RuntimeError("image download failed")
            try:
                uploaded = await app.save_file(path)
                if not uploaded:
                    raise RuntimeError("Telegram photo upload failed")
                media = await app.invoke(raw.functions.messages.UploadMedia(
                    peer=peer,
                    media=raw.types.InputMediaUploadedPhoto(file=uploaded),
                ))
                photo = Photo._parse(app, media.photo)
                if not photo or not photo.sizes:
                    raise RuntimeError("Telegram did not return a reusable photo")
                file_id = photo.sizes[-1].file_id
                blocks.append({"type": "photo", "photo": {"type": "photo", "media": file_id}})
            finally:
                cleanup_file(path)
        slideshow = {"type": "slideshow", "blocks": blocks}
        rich_blocks = [slideshow]
        if caption:
            rich_blocks.append({"type": "paragraph", "text": caption})
        response = await http.post(f"https://api.telegram.org/bot{token}/editMessageText", json={
            "inline_message_id": message_id,
            "rich_message": {"blocks": rich_blocks},
            "reply_markup": {"inline_keyboard": [[{"text": "🔗 Open post", "url": url}]]},
        })
        if not response.json().get("ok"):
            raise RuntimeError("Telegram rich slideshow edit failed")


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
    match = re.search(URL_REGEX, text or "")
    return match[0] if match else None


def platform_name(url: str) -> str:
    host = urlsplit(url).hostname or ""
    if host == "instagram.com" or host.endswith(".instagram.com"):
        return "Instagram"
    if host == "tiktok.com" or host.endswith(".tiktok.com"):
        return "TikTok"
    return "X"


# ---------------------------------------------------------------------------
# Message mode
# ---------------------------------------------------------------------------
@app.on_message(filters.regex(URL_REGEX) & filters.text & filters.private)
async def handle_url(client: Client, message: Message):
    """Download media from a supported post URL."""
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
    if platform_name(url) == "TikTok" and not await is_slideshow(url):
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

    platform = platform_name(url)

    await inline_query.answer(
        [
            InlineQueryResultArticle(
                title=f"⬇️ Download {platform} media",
                description=url,
                input_message_content=InputTextMessageContent("⏳ Downloading…"),
                reply_markup=placeholder_keyboard(url),
            )
        ],
        cache_time=0,
        is_personal=True,
    )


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
            await client.edit_inline_text(message_id, text=text)
        except Exception as e:
            log.warning("inline edit_text failed: %s", str(e)[:120])

    if not url:
        return await edit_text("❌ Send an Instagram, TikTok, or X post link.")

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
        caption = limit_caption(first.get("caption")) or ""

        if first["type"] == "image" and sum(m.get("type") == "image" for m in results) > 1:
            await edit_inline_slideshow(message_id, results, caption, url, user_id)
            return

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

        # reply_markup is left untouched: an empty inline keyboard is rejected
        # with REPLY_MARKUP_INVALID, so the "Open post" button stays.
        await client.edit_inline_media(message_id, media=media)
    except Exception as e:
        log.exception("inline failed user=%s url=%s", user_id, url)
        await edit_text(f"❌ Something went wrong: {str(e)[:150]}")
    finally:
        for path in temp_files:
            cleanup_file(path)


if __name__ == "__main__":
    log.info("bot starting")
    app.run()
