FROM python:3.11-slim

# yt-dlp stable 2026.11.23 requires Python 3.11+.
# Deno is the recommended JS runtime for yt-dlp-ejs (minimum 2.3.0).
ARG DENO_VERSION=2.9.8
ARG DENO_SHA256=e890975bc2549807bbcc0b584ffafda72cc7c93349dd99c80483dd784f6c4609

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
    VIDEOLAB_MAX_PENDING_TASKS=10 \
    OMP_NUM_THREADS=1 \
    OPENBLAS_NUM_THREADS=1 \
    MKL_NUM_THREADS=1 \
    NUMEXPR_NUM_THREADS=1 \
    FFMPEG_PATH=/usr/bin/ffmpeg \
    FFPROBE_PATH=/usr/bin/ffprobe \
    WEB_CONCURRENCY=1 \
    DENO_NO_UPDATE_CHECK=1

# Runtime dependencies: FFmpeg/FFprobe for media, ca-certificates for HTTPS.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
 && rm -rf /var/lib/apt/lists/*

# Install Deno from the official GitHub release with SHA-256 verification.
# Only the single binary is kept; the zip and extracted tree are removed.
RUN python -c "import urllib.request; urllib.request.urlretrieve('https://github.com/denoland/deno/releases/download/v${DENO_VERSION}/deno-x86_64-unknown-linux-gnu.zip', '/tmp/deno.zip')" \
 && echo "${DENO_SHA256}  /tmp/deno.zip" | sha256sum -c - \
 && python -c "import zipfile; zipfile.ZipFile('/tmp/deno.zip').extractall('/tmp/deno')" \
 && install -m 0755 /tmp/deno/deno-x86_64-unknown-linux-gnu/deno /usr/local/bin/deno \
 && rm -rf /tmp/deno /tmp/deno.zip \
 && deno --version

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
