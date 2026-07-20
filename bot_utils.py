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
def _clamp(val: float, min_val: float, max_val: float) -> float:
    return max(min_val, min(max_val, val))


def _get_layout(n: int) -> list[int]:
    """
    Determine the number of columns in each row for a collage of n images.
    Returns a list of integers, where each integer is the number of columns in that row.
    """
    layouts = {
        1: [1],
        2: [2],
        3: [1, 2],
        4: [2, 2],
        5: [2, 3],
        6: [3, 3],
        7: [3, 2, 2],
        8: [3, 3, 2],
        9: [3, 3, 3],
        10: [2, 2, 3, 3],
    }
    if n in layouts:
        return layouts[n]

    # For larger n, dynamically partition the elements to avoid empty spaces.
    # We prefer rows of 3 or 4 columns, and if needed, 2 columns.
    if n % 3 == 0:
        return [3] * (n // 3)
    elif n % 3 == 1:
        return [3] * ((n - 4) // 3) + [4]
    else:  # n % 3 == 2
        return [3] * ((n - 2) // 3) + [2]


def make_collage(image_urls: list[str], canvas_width: int = 1080) -> str:
    """
    Download all images and stitch them into a grid collage with variable-height
    rows and dynamic column widths preserving aspect ratio.

    Layout:
    - Images are arranged into rows based on the number of images.
    - Each row's column slots are scaled based on the aspect ratios of the images
      in that row so that every row perfectly spans the canvas width with
      minimal to no cropping.
    - The photo-count badge (1/n) on the first cell is removed.

    Returns the path to a JPEG temp file. Caller must delete it.
    """
    n = len(image_urls)
    if n == 0:
        raise ValueError("No images to make a collage from")

    layout = _get_layout(n)
    sep = 4  # px between cells
    bg_color = (15, 15, 15)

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
        img if img is not None else Image.new("RGB", (300, 300), bg_color)
        for img in images
    ]

    # --- split images into rows ---
    rows_imgs = []
    idx = 0
    for row_cols in layout:
        rows_imgs.append(images[idx : idx + row_cols])
        idx += row_cols

    # --- calculate row heights and column widths ---
    row_heights = []
    row_widths_list = []
    for row in rows_imgs:
        row_cols = len(row)
        available_w = canvas_width - sep * (row_cols - 1)
        
        # Calculate aspect ratios of images in this row (clamped to avoid extreme distortion)
        ratios = [_clamp(img.width / img.height, 0.5, 2.0) for img in row]
        sum_ratios = sum(ratios)
        
        row_h = round(available_w / sum_ratios)
        row_heights.append(row_h)
        
        # Widths of each cell in this row
        widths = [round(row_h * r) for r in ratios]
        diff = available_w - sum(widths)
        if diff != 0 and widths:
            widths[-1] += diff
        row_widths_list.append(widths)

    # --- create canvas ---
    canvas_h = sum(row_heights) + sep * (len(rows_imgs) - 1)
    canvas = Image.new("RGB", (canvas_width, canvas_h), bg_color)

    # --- paste images ---
    y_offset = 0
    for row_idx, (row, row_h, widths) in enumerate(zip(rows_imgs, row_heights, row_widths_list)):
        x_offset = 0
        for i, img in enumerate(row):
            target_w = widths[i]
            target_h = row_h

            img_ratio = img.width / img.height
            target_ratio = target_w / target_h

            if img_ratio > target_ratio:
                # Scale by height, crop width
                scale_h = target_h
                scale_w = round(img.width * scale_h / img.height)
                img_scaled = img.resize((scale_w, scale_h), Image.LANCZOS)
                crop_x = (scale_w - target_w) // 2
                img_final = img_scaled.crop((crop_x, 0, crop_x + target_w, target_h))
            else:
                # Scale by width, crop height
                scale_w = target_w
                scale_h = round(img.height * scale_w / img.width)
                img_scaled = img.resize((scale_w, scale_h), Image.LANCZOS)
                crop_y = (scale_h - target_h) // 2
                img_final = img_scaled.crop((0, crop_y, target_w, crop_y + target_h))

            canvas.paste(img_final, (x_offset, y_offset))
            x_offset += target_w + sep

        y_offset += row_h + sep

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
