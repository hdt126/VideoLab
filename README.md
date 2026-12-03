# VideoLab

An all-in-one video processing application built with Python, Flask, FFmpeg, OpenCV and yt-dlp. It can run entirely on your own Windows machine, or as a hosted web service when deployed to a platform such as Render.

> Use VideoLab only with content you own or are authorized to process. It does not bypass DRM, paywalls, or access controls.

---

## Main features

| Tool | What it does |
| --- | --- |
| **Dashboard** | Application overview, recent tasks, tool status, disk usage |
| **Downloader** | Analyze a public URL and download either **MP4 video** or **MP3 audio** |
| **Converter** | Convert between MP4, MKV, MOV, AVI and WebM; change resolution, FPS, CRF/bitrate; batch up to 20 files |
| **Compressor** | CRF/bitrate-based compression with before/after size comparison |
| **Cutter** | Fast (stream copy) or accurate (re-encode) cutting with audio kept |
| **Subtitle Remover** | Remove soft subtitle tracks with FFmpeg, or remove burned-in subtitles with OpenCV inpainting |
| **Text Remover** | Select multiple regions with the mouse, preview, inpaint with Telea/Navier-Stokes, optical-flow mask tracking and temporal blending; keeps original audio |
| **Subtitle Extractor** | Extract subtitle tracks to SRT, ASS or VTT (ZIP for multiple tracks) |
| **Video Information** | FFprobe-based metadata, stream tables and thumbnail |
| **Task History** | Queue, progress, cancellation and status for every job |
| **Settings** | Tool checks, resource modes, FFmpeg path, upload limit, cleanup and port |

Screenshots are not included in this repository yet.

---

## Technology stack

- Python 3.10+ (3.11+ recommended; yt-dlp 2026.11.23 requires 3.11+, while Python 3.10 uses the latest compatible release, 2026.10.21)
- Flask 3.x + Waitress
- FFmpeg / FFprobe 9.1 Essentials
- OpenCV (`opencv-python-headless`) + NumPy
- yt-dlp
- Vanilla HTML / CSS / JavaScript (no frontend framework)

---

## Requirements

- Windows 10 64-bit for the desktop scripts.
- Python 3.10 or newer (3.11+ recommended for the newest yt-dlp).
- FFmpeg and FFprobe executables (with `libx264`, `aac`, `libmp3lame`, `libvpx-vp9`, `libopus`).
- Roughly 1–2 GB free disk space for temporary video files.

Python packages are listed in `requirements.txt`. FFmpeg is a standalone executable and is **not** a Python package.

---

## 1. Install Python

Install Python 3.10+ from <https://www.python.org/downloads/windows/> and select **Add Python to PATH** during setup. Python 3.11+ receives the newest yt-dlp (2026.11.23); on Python 3.10, `requirements.txt` automatically selects yt-dlp 2026.10.21, the newest release that still supports it. Upgrading to 3.11+ is recommended for the latest YouTube fixes.

For YouTube downloads, install a JavaScript runtime — **Deno >=2.3** is recommended (<https://deno.com>); Node >=22 also works. On Windows without a supported runtime, the Downloader shows a clear warning but the rest of VideoLab keeps working.

## 2. Install FFmpeg

Download a Windows build from <https://www.gyan.dev/ffmpeg/builds/> and extract it. Place the executables in either location:

```text
VideoLab/tools/ffmpeg/bin/ffmpeg.exe
VideoLab/tools/ffmpeg/bin/ffprobe.exe
```

...or any directory of your choice configured through Settings or environment variables.

## 3. Configure FFmpeg

VideoLab resolves executables in this order:

1. `Settings → FFmpeg directory`
2. `FFMPEG_PATH` / `FFPROBE_PATH` environment variables
3. OS PATH and the bundled `tools/ffmpeg` directory

A path variable may point to a **directory** containing the executable or directly to the `.exe` file:

```bat
set FFMPEG_PATH=C:\ffmpeg\bin
set FFPROBE_PATH=C:\ffmpeg\bin\ffprobe.exe
```

If FFmpeg is missing, the application still starts: a banner and Settings show a clear warning, and FFmpeg-dependent tasks return a readable error.

---

## 4. Install the project

```bat
setup.bat
```

`setup.bat` creates `.venv`, installs `requirements.txt` and checks FFmpeg. It does not change your system Python or Windows PATH.

## 5. Start the application

```bat
start.bat
```

Open <http://127.0.0.1:5000>. Keep the command window open while using the app. If the browser does not open automatically, paste the URL manually. Use `127.0.0.1`, not `localhost` and not `https://`.

---

## How to use each tool

1. **Downloader** — paste a public URL, choose **Download MP4** or **Download MP3**, optionally pick a quality tier that the source actually offers, then press **Download**. Progress, speed, ETA, cancellation and errors are shown in the task card.
2. **Converter** — drop one or more videos, choose a quality preset and output format, then start. Each file becomes an independent task.
3. **Compressor** — upload one video, choose H.264/H.265, CRF or bitrate and resolution, then compare the result.
4. **Cutter** — enter start/end times or use the preview timeline. Choose **Fast** for stream copy or **Accurate** for frame-precise re-encoding.
5. **Subtitle Remover** — use the **Track** tab to drop subtitle streams without re-encoding video, or the **Burned-in** tab to select a region and time range for OpenCV inpainting.
6. **Text Remover** — upload, draw one or more regions on the video, preview before/after, choose the time range, then export. Audio is preserved.
7. **Subtitle Extractor** — pick text subtitle tracks and export SRT, ASS or VTT.
8. **Video Information** — upload a video to inspect container, codecs, resolution, FPS, bitrate, streams and thumbnail.
9. **Task History** — monitor, cancel or clear finished tasks.

---

## Environment variables

See `.env.example`. Main variables:

| Variable | Purpose |
| --- | --- |
| `VIDEOLAB_SECRET_KEY` | Flask secret; a random value is generated if unset |
| `PORT` / `VIDEOLAB_PORT` | Server port; Render injects `PORT`, local desktop uses `5000`, container default is `10000` |
| `VIDEOLAB_HOST` | Bind address (default `127.0.0.1`; Docker uses `0.0.0.0`) |
| `VIDEOLAB_NO_BROWSER` | Set to `1` to disable auto-opening the browser |
| `VIDEOLAB_AUTH` | `1` enables single-admin web login; local `start.bat` sets `0` |
| `VIDEOLAB_COOKIE_SECURE` | `1` for HTTPS deployments; local HTTP mode uses `0` |
| `VIDEOLAB_ADMIN_USERNAME` / `VIDEOLAB_ADMIN_PASSWORD` | Single admin credentials; no defaults |
| `VIDEOLAB_CLOUD` | `1` marks a hosted deployment and shows the ephemeral-storage warning |
| `VIDEOLAB_MAX_WORKERS` | Cloud hard cap for concurrent video tasks (Render Free: `1`) |
| `VIDEOLAB_MAX_UPLOAD_MB` | Cloud hard cap for uploads (Render Free: `100`) |
| `VIDEOLAB_MAX_PENDING_TASKS` | Max queued/running tasks (Render Free: `10`; extra jobs get HTTP 429) |
| `VIDEOLAB_COOKIE_FILE` | Optional Netscape cookie file (for example a Render Secret File at `/etc/secrets/cookies.txt`). Contents are never logged or returned by the API |
| `FFMPEG_PATH` / `FFPROBE_PATH` | Executable path or containing directory |
| `VIDEOLAB_ALLOW_LOCALHOST` | Set to `1` only for local tests; disabled by default to prevent SSRF |
| `VIDEOLAB_DEBUG` | Set to `1` to expose raw API errors; logs always go to `logs/videolab.log` |

---

## Privacy and data handling

VideoLab behaves differently depending on how it is run:

| Mode | Where video is processed | Where files are stored |
|---|---|---|
| **Local desktop** (`start.bat` on Windows) | On your own computer | `uploads/`, `outputs/`, `temp/` inside the project; no external upload |
| **Hosted web** (Docker / Render) | On the hosting server | Server-local `uploads/`, `outputs/`, `temp/` |

In hosted mode, files you upload **are sent to the hosting server** for processing. They are not kept private to your browser. The single-admin account controls access to the web interface, but the server operator controls the underlying storage.

Render Free uses an **ephemeral filesystem**: uploaded videos, generated outputs and logs may be lost when the service restarts or redeploys. Do not treat Render Free as permanent storage. Use persistent disk or object storage before relying on it for long-term retention. Output retention is configurable in Settings and cleanup is manual with explicit confirmation.

No analytics, telemetry, or third-party cloud storage is integrated by default. Downloader sends public URLs to yt-dlp to fetch permitted content; it does not bypass DRM or access controls.

---

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| “This site can't be reached” | Wait for `Running at http://127.0.0.1:5000`, keep the window open, paste the URL manually |
| “FFmpeg not found” | Configure Settings or set `FFMPEG_PATH` / `FFPROBE_PATH` |
| Download blocked as internal address | Do not use localhost/private URLs unless testing with `VIDEOLAB_ALLOW_LOCALHOST=1` |
| Upload rejected | Reduce file size or raise the upload limit in Settings |
| YouTube says “không trả player response” | Open **Settings → Chẩn đoán YouTube** (or `/api/downloader/diagnostics`). Read **Lỗi gần nhất** and press **Chẩn đoán sâu** for one safe, verbose probe. If `youtube_ready` is true and the probe still fails, YouTube is refusing the server IP (hosting/datacenter limitation), not a missing package. Try another network/region or a legitimate cookie file via `VIDEOLAB_COOKIE_FILE` |
| YouTube returns HTTP 429 / “PO Token Providers: none” | This is rate limiting from the server IP, not a missing package. Wait 15–30 minutes; if it persists, the hosting IP is blocked. Try another network or a legitimate cookie file via `VIDEOLAB_COOKIE_FILE`. The PO Token line is informational |
| A task failed with FFmpeg error | Open Task History; check free disk space and the log in `logs/` |
| Text removal leaves artifacts | Use tighter regions, increase mask dilation, try Navier-Stokes and keep temporal smoothing enabled |

---

## Known limitations

- Burned-in text/subtitle removal is best-effort restoration, not perfect recovery.
- Bitmap subtitles (PGS/DVD) cannot be converted to SRT/ASS/VTT because OCR is not included.
- Fast cut uses keyframes and is less precise than accurate cut.
- Downloader supports public, permitted sources only; no DRM, paywall, live or private content.
- YouTube may reject player responses from datacenter/cloud IPs even when yt-dlp, `yt-dlp-ejs` and Deno are installed. VideoLab reports this as an IP-block category and exposes safe diagnostics; it does not use proxies, IP rotation, CAPTCHA evasion or cookie logging.
- AV1/H.265/VP9 encoding is slow on modest CPUs.
- Web deployments use a single administrator account created from environment variables; there is no public registration or multi-tenancy.
- ffmpeg build from gyan.dev Essentials is GPL; review license obligations before redistribution.

---

## Deployment

For Linux/container hosting, FFmpeg is installed in the image and `FFMPEG_PATH` / `FFPROBE_PATH` point to `/usr/bin`. The container uses Gunicorn with one worker (task state is in memory) and listens on `${PORT:-10000}`.

```bash
docker build -t videolab .
docker run -p 10000:10000 \
  -e VIDEOLAB_SECRET_KEY=... \
  -e VIDEOLAB_ADMIN_USERNAME=admin \
  -e VIDEOLAB_ADMIN_PASSWORD=... \
  videolab
```

Web authentication is enabled by default (`VIDEOLAB_AUTH=1`). Set the admin credentials through environment variables; no public registration is provided. The local `start.bat` sets `VIDEOLAB_AUTH=0` for a single-user desktop session.

`render.yaml` provisions a free Docker web service with `/health` checks. Render's filesystem is ephemeral: uploaded and generated videos are not permanently stored. Add persistent/object storage before relying on it for long-term hosting. Production deployment has not been executed as part of this release.

---

## Tests

```bat
.venv\Scripts\python.exe -m unittest tests.test_videolab -v
```

The suite creates small synthetic videos with FFmpeg and does not use personal media.

GitHub Actions (`.github/workflows/ci.yml`) runs the same suite on Python 3.11 + FFmpeg, checks `yt-dlp` and `yt-dlp-ejs`, then builds the Docker image, starts the container, checks `/health`, and verifies `ffmpeg`, `ffprobe`, `deno`, `yt-dlp` and `yt-dlp-ejs` inside the container. CI uses only dummy non-secret values.

---

## License

No license has been granted by the project owner yet. The repository is published without a `LICENSE` file; all rights are reserved unless a license is added later.
