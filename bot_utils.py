import os
import io
import math
import asyncio
import tempfile
import threading
import concurrent.futures
from PIL import Image, ImageDraw, ImageFilter
from pyrogram import Client
from pyrogram.types import Message, InputMediaPhoto, InputMediaVideo
from extractors.utils import url_to_io_file, url_to_disk_file, get_video_metadata, cleanup_file, download_content


# ---------------------------------------------------------------------------
# Collage builder
# ---------------------------------------------------------------------------
def make_collage(image_urls: list[str], max_cell_size: int = 720) -> str:
    """
    Download all images and stitch them into a beautiful grid collage.

    Layout rules:
    - 1 image  → 1×1
    - 2 images → 1×2
    - 3 images → 1×3
    - 4 images → 2×2
    - 5–6      → 2×3
    - 7–9      → 3×3
    - 10+      → ceil-sqrt × ceil-sqrt grid

    Each image is fit inside a cell (no cropping) with a dark blurred
    background filling the letterbox area.  A 4 px separator is drawn
    between cells.

    Returns the path to a JPEG temp file.  Caller must delete it.
    """
    n = len(image_urls)
    if n == 0:
        raise ValueError("No images to make a collage from")

    # --- determine grid dimensions ---
    if n == 1:
        cols, rows = 1, 1
    elif n == 2:
        cols, rows = 2, 1
    elif n == 3:
        cols, rows = 3, 1
    elif n == 4:
        cols, rows = 2, 2
    elif n <= 6:
        cols, rows = 3, 2
    elif n <= 9:
        cols, rows = 3, 3
    else:
        cols = math.ceil(math.sqrt(n))
        rows = math.ceil(n / cols)

    cell_w = max_cell_size
    cell_h = max_cell_size
    sep = 4
    bg_color = (18, 18, 18)          # near-black
    sep_color = (30, 30, 30)         # very dark separator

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

    # filter out failed downloads but keep slot count stable for grid
    images = [img if img is not None else Image.new("RGB", (cell_w, cell_h), bg_color)
              for img in images]

    # --- compose canvas ---
    canvas_w = cols * cell_w + (cols - 1) * sep
    canvas_h = rows * cell_h + (rows - 1) * sep
    canvas = Image.new("RGB", (canvas_w, canvas_h), bg_color)

    for idx, img in enumerate(images):
        row = idx // cols
        col = idx % cols
        x = col * (cell_w + sep)
        y = row * (cell_h + sep)

        # --- blurred background (letterbox filler) ---
        bg = img.copy().resize((cell_w, cell_h), Image.LANCZOS)
        bg = bg.filter(ImageFilter.GaussianBlur(radius=20))
        # darken it
        dark = Image.new("RGB", (cell_w, cell_h), (0, 0, 0))
        bg = Image.blend(bg, dark, alpha=0.45)
        canvas.paste(bg, (x, y))

        # --- fit image inside cell (letterbox, no crop) ---
        img_ratio = img.width / img.height
        cell_ratio = cell_w / cell_h
        if img_ratio > cell_ratio:
            fit_w = cell_w
            fit_h = round(cell_w / img_ratio)
        else:
            fit_h = cell_h
            fit_w = round(cell_h * img_ratio)

        img_resized = img.resize((fit_w, fit_h), Image.LANCZOS)
        paste_x = x + (cell_w - fit_w) // 2
        paste_y = y + (cell_h - fit_h) // 2
        canvas.paste(img_resized, (paste_x, paste_y))

    # --- draw photo-count badge on first cell (top-right corner) ---
    if n > 1:
        badge_text = f"1/{n}"
        draw = ImageDraw.Draw(canvas)
        pad = 8
        font_size = 26
        # simple filled rectangle badge
        bx1 = sep + cell_w - 70
        by1 = sep + 10
        bx2 = sep + cell_w - pad
        by2 = sep + 10 + font_size + pad
        draw.rounded_rectangle([bx1, by1, bx2, by2], radius=6, fill=(0, 0, 0, 200))
        draw.text(((bx1 + bx2) / 2, (by1 + by2) / 2), badge_text,
                  fill=(255, 255, 255), anchor="mm")

    # --- save to temp file ---
    fd, path = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    canvas.save(path, "JPEG", quality=90, optimize=True)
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
    video_files = []   # paths to clean up

    for media in media_data:
        if media["type"] == "image":
            pics.append(InputMediaPhoto(
                url_to_io_file(media["url"], "jpg"),
                caption=media.get("caption"),
            ))

        elif media["type"] == "video":
            video_path = url_to_disk_file(media["url"], "mp4")

            if not video_path or not os.path.exists(video_path) or os.path.getsize(video_path) == 0:
                continue

            video_files.append(video_path)

            # Try thumbnail URL first, then fall back to ffmpeg
            thumb_path = _get_thumb(media)
            if thumb_path:
                video_files.append(thumb_path)
                # Still extract duration/dimensions via ffprobe (no thumbnail needed)
                _, duration, width, height = get_video_metadata(video_path)
            else:
                thumb_path, duration, width, height = get_video_metadata(video_path)
                if thumb_path:
                    video_files.append(thumb_path)

            vids.append(InputMediaVideo(
                video_path,
                thumb=thumb_path,
                duration=duration,
                width=width,
                height=height,
                caption=media.get("caption"),
            ))

    # Split into chunks of 10 (Telegram limit)
    pic_chunks = [pics[i: i + 10] for i in range(0, len(pics), 10)]
    vid_chunks = [vids[i: i + 10] for i in range(0, len(vids), 10)]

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
        "-o", output_template,
        post_url,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    _, stderr = await process.communicate()

    if process.returncode != 0:
        await message.reply(
            f"❌ yt-dlp failed: `{stderr.decode()[:200]}`", quote=True
        )
        try:
            os.rmdir(request_dir)
        except OSError:
            pass
        return

    video_files = [
        f for f in os.listdir(request_dir)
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
    thumbnail_path, duration, width, height = get_video_metadata(video_path)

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
