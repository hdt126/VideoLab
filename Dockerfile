FROM python:3.10-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=10000 \
    VIDEOLAB_HOST=0.0.0.0 \
    VIDEOLAB_NO_BROWSER=1 \
    VIDEOLAB_AUTH=1 \
    VIDEOLAB_ALLOW_LOCALHOST=0 \
    VIDEOLAB_DEBUG=0 \
    VIDEOLAB_CLOUD=1 \
    VIDEOLAB_MAX_WORKERS=1 \
    VIDEOLAB_MAX_UPLOAD_MB=100 \
    FFMPEG_PATH=/usr/bin/ffmpeg \
    FFPROBE_PATH=/usr/bin/ffprobe \
    WEB_CONCURRENCY=1

# FFmpeg + FFprobe are required for every processing tool.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN mkdir -p uploads outputs temp logs instance

EXPOSE 10000

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','10000')+'/health', timeout=3).read()"

# One worker: task state is in memory. Gunicorn uses the thread class so
# FFmpeg subprocesses do not block HTTP requests.
CMD gunicorn --worker-class gthread --workers 1 --threads 8 \
    --bind 0.0.0.0:${PORT} --timeout 900 --graceful-timeout 60 \
    --access-logfile - --error-logfile - app:app
