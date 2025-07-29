FROM python:3.11-slim-bullseye
WORKDIR /app
COPY . .
RUN pip install --no-cache-dir -r requirements.txt && \
    apt-get update && \
    apt-get install -qq curl xz-utils -y && \
    curl -L "https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-arm64-static.tar.xz" -o /tmp/ffmpeg.tar.xz && \
    mkdir -p /tmp/ffmpeg && \
    tar -xf /tmp/ffmpeg.tar.xz --strip-components 1 -C /tmp/ffmpeg && \
    mv /tmp/ffmpeg/ff* /usr/local/bin/
CMD ["python", "main.py"]