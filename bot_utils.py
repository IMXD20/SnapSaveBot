import os
import io
import math
import asyncio
import tempfile
import concurrent.futures
from PIL import Image, ImageDraw
from pyrogram import Client
from pyrogram.types import Message, InputMediaPhoto, InputMediaVideo
from extractors.utils import (
    url_to_io_file,
    url_to_disk_file,
    get_video_metadata,
    cleanup_file,
    download_content,
)


# ---------------------------------------------------------------------------
# Collage builder
# ---------------------------------------------------------------------------
def make_collage(image_urls: list[str], canvas_width: int = 1080) -> str:
    """
    Download all images and stitch them into a grid collage with variable-height
    rows so that the least amount of each image is cropped.

    Layout:
    - Images are arranged into rows of `cols` columns.
    - Each row's height = max(scaled height of images in that row) when each
      image is scaled to fill the column width exactly.
    - Images are then center-cropped only horizontally if they are wider than
      the column slot — vertical content is never cropped.

    This gives a result similar to Telegram's native album layout.

    Returns the path to a JPEG temp file.  Caller must delete it.
    """
    n = len(image_urls)
    if n == 0:
        raise ValueError("No images to make a collage from")

    # --- determine number of columns ---
    if n == 1:
        cols = 1
    elif n == 2:
        cols = 2
    elif n <= 4:
        cols = 2
    elif n <= 9:
        cols = 3
    else:
        cols = math.ceil(math.sqrt(n))

    sep = 4  # px between cells
    bg_color = (15, 15, 15)

    col_w = (canvas_width - sep * (cols - 1)) // cols  # width of each column slot

    # --- download all images in parallel ---
    def _fetch(url: str) -> Image.Image | None:
        try:
            data = download_content(url)
            img = Image.open(io.BytesIO(data)).convert("RGB")
            return img
        except Exception:
            return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(n, 8)) as pool:
        images = list(pool.map(_fetch, image_urls))

    # replace failed downloads with a placeholder
    images = [
        img if img is not None else Image.new("RGB", (col_w, col_w), bg_color)
        for img in images
    ]

    # --- split images into rows ---
    rows_imgs = [images[i : i + cols] for i in range(0, n, cols)]

    # --- calculate row heights ---
    # Each image in a row is conceptually scaled to col_w wide;
    # the row height = max of those scaled heights (most portrait image wins).
    row_heights = []
    for row in rows_imgs:
        max_h = 0
        for img in row:
            scaled_h = round(col_w * img.height / img.width)
            max_h = max(max_h, scaled_h)
        row_heights.append(max_h)

    canvas_h = sum(row_heights) + sep * (len(rows_imgs) - 1)
    canvas = Image.new("RGB", (canvas_width, canvas_h), bg_color)

    y_offset = 0
    for row_idx, (row, row_h) in enumerate(zip(rows_imgs, row_heights)):
        x_offset = 0
        for img in row:
            # Scale image so its height exactly fills row_h
            scale_h = row_h
            scale_w = round(img.width * row_h / img.height)

            img_scaled = img.resize((scale_w, scale_h), Image.LANCZOS)

            # Center-crop horizontally only if scaled width > col_w
            if scale_w > col_w:
                crop_x = (scale_w - col_w) // 2
                img_final = img_scaled.crop((crop_x, 0, crop_x + col_w, scale_h))
            else:
                # image narrower than col_w (shouldn't normally happen) — pad sides
                img_final = Image.new("RGB", (col_w, scale_h), bg_color)
                img_final.paste(img_scaled, ((col_w - scale_w) // 2, 0))

            canvas.paste(img_final, (x_offset, y_offset))
            x_offset += col_w + sep

        y_offset += row_h + sep

    # --- draw photo-count badge on first cell (top-right corner) ---
    if n > 1:
        badge_text = f"1/{n}"
        draw = ImageDraw.Draw(canvas)
        pad = 8
        font_size = 26
        bx2 = col_w - pad
        bx1 = bx2 - 62
        by1 = pad
        by2 = pad + font_size + pad
        draw.rounded_rectangle([bx1, by1, bx2, by2], radius=6, fill=(0, 0, 0, 180))
        draw.text(
            ((bx1 + bx2) / 2, (by1 + by2) / 2),
            badge_text,
            fill=(255, 255, 255),
            anchor="mm",
        )

    # --- save to temp file ---
    fd, path = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    canvas.save(path, "JPEG", quality=92, optimize=True)
    return path


def _get_thumb(media: dict) -> str | None:
    """
    Return a local thumbnail path for a video media item.

    Priority:
      1. thumbnail URL from the extractor result  → download to a temp file
      2. ffmpeg frame extraction from the video file (fallback)

    The caller is responsible for deleting the returned file.
    """
    thumb_url: str | None = media.get("thumbnail")
    if thumb_url:
        try:
            thumb_io = url_to_io_file(thumb_url, "jpg")
            fd, thumb_path = tempfile.mkstemp(suffix=".jpg")
            with os.fdopen(fd, "wb") as f:
                f.write(thumb_io.read())
            return thumb_path
        except Exception:
            pass  # fall through to ffmpeg
    return None


async def handle_media_download(client: Client, message: Message, media_data: list):
    """
    Generic handler to download and send media.
    media_data: list of dicts with 'type' ('image' or 'video'),
                'url', optional 'caption', optional 'thumbnail'.
    """
    pics = []
    vids = []
    video_files = []  # paths to clean up

    for media in media_data:
        if media["type"] == "image":
            io_file = await asyncio.to_thread(url_to_io_file, media["url"], "jpg")
            pics.append(
                InputMediaPhoto(
                    io_file,
                    caption=media.get("caption"),
                )
            )

        elif media["type"] == "video":
            video_path = await asyncio.to_thread(url_to_disk_file, media["url"], "mp4")

            if (
                not video_path
                or not os.path.exists(video_path)
                or os.path.getsize(video_path) == 0
            ):
                continue

            video_files.append(video_path)

            # Try thumbnail URL first, then fall back to ffmpeg
            thumb_path = await asyncio.to_thread(_get_thumb, media)
            if thumb_path:
                video_files.append(thumb_path)
                # Still extract duration/dimensions via ffprobe (no thumbnail needed)
                _, duration, width, height = await asyncio.to_thread(
                    get_video_metadata, video_path
                )
            else:
                thumb_path, duration, width, height = await asyncio.to_thread(
                    get_video_metadata, video_path
                )
                if thumb_path:
                    video_files.append(thumb_path)

            vids.append(
                InputMediaVideo(
                    video_path,
                    thumb=thumb_path,
                    duration=duration,
                    width=width,
                    height=height,
                    caption=media.get("caption"),
                )
            )

    # Split into chunks of 10 (Telegram limit)
    pic_chunks = [pics[i : i + 10] for i in range(0, len(pics), 10)]
    vid_chunks = [vids[i : i + 10] for i in range(0, len(vids), 10)]

    try:
        for chunk in pic_chunks:
            if chunk:
                await message.reply_media_group(chunk, quote=True)

        for chunk in vid_chunks:
            if chunk:
                await message.reply_media_group(chunk, quote=True)

    except Exception as e:
        await message.reply(f"❌ Error: {str(e)[:200]}", quote=True)
    finally:
        for path in video_files:
            cleanup_file(path)


async def download_as_ytdlp(client: Client, message: Message, post_url: str):
    """Download video using yt-dlp and send it."""

    request_dir = tempfile.mkdtemp()
    output_template = os.path.join(request_dir, "%(title)s.%(ext)s")

    process = await asyncio.create_subprocess_exec(
        "yt-dlp",
        "--no-warnings",
        "--no-check-certificate",
        "-o",
        output_template,
        post_url,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    _, stderr = await process.communicate()

    if process.returncode != 0:
        await message.reply(f"❌ yt-dlp failed: `{stderr.decode()[:200]}`", quote=True)
        try:
            os.rmdir(request_dir)
        except OSError:
            pass
        return

    video_files = [
        f
        for f in os.listdir(request_dir)
        if f.endswith((".mp4", ".mkv", ".webm", ".mov"))
    ]

    if not video_files:
        await message.reply("❌ No video file found after download.", quote=True)
        try:
            os.rmdir(request_dir)
        except OSError:
            pass
        return

    video_path = os.path.join(request_dir, video_files[0])
    thumbnail_path, duration, width, height = await asyncio.to_thread(
        get_video_metadata, video_path
    )

    try:
        await message.reply_video(
            video_path,
            thumb=thumbnail_path,
            duration=duration,
            width=width,
            height=height,
            quote=True,
        )
    finally:
        cleanup_file(video_path)
        if thumbnail_path:
            cleanup_file(thumbnail_path)
        try:
            os.rmdir(request_dir)
        except OSError:
            pass
