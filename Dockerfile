FROM python:3.13-alpine

# Unbuffered stdout so log lines appear immediately in `docker logs`.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Runtime deps: ffmpeg ships ffprobe too; libjpeg/zlib give Pillow its JPEG
# encoder when no musllinux wheel is available.
RUN apk add --no-cache ffmpeg libjpeg-turbo zlib \
    && adduser -D -u 10001 bot

# Dependencies first, code second: source edits no longer bust the pip layer.
COPY requirements.txt .
RUN apk add --no-cache --virtual .build-deps \
        gcc musl-dev python3-dev libffi-dev libjpeg-turbo-dev zlib-dev \
    && pip install -r requirements.txt \
    && apk del .build-deps

COPY --chown=bot:bot . .

USER bot

CMD ["python", "main.py"]
