FROM python:3.13-alpine

WORKDIR /app
COPY . .

# Install build dependencies, ffmpeg dependencies, and ffmpeg
RUN apk add --no-cache --virtual .build-deps gcc musl-dev python3-dev libffi-dev \
    && apk add --no-cache curl xz \
    && pip install --no-cache-dir -r requirements.txt \
    && curl -L "https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-arm64-static.tar.xz" -o /tmp/ffmpeg.tar.xz \
    && mkdir -p /tmp/ffmpeg \
    && tar -xf /tmp/ffmpeg.tar.xz --strip-components 1 -C /tmp/ffmpeg \
    && mv /tmp/ffmpeg/ff* /usr/local/bin/ \
    && apk del .build-deps \
    && rm -rf /tmp/ffmpeg /tmp/ffmpeg.tar.xz \
    && chmod +x start.sh

CMD ["./start.sh"]

