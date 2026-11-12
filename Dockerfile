FROM python:3.13-alpine

WORKDIR /app
COPY . .

RUN apk add --no-cache --virtual .build-deps gcc musl-dev python3-dev libffi-dev \
    && pip install --no-cache-dir -r requirements.txt \
    && apk del .build-deps

RUN apk add --no-cache ffmpeg

CMD ["python", "main.py"]
