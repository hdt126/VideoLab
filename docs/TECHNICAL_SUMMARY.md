# VideoLab — Technical Summary

This document describes the public-safe architecture of VideoLab. It contains no machine-specific paths, credentials, or personal data.

## Architecture

```text
app.py                     Flask routes, JSON API, startup validation, error handlers
config.py                  Settings, paths, resource limits, upload limit
backend/
  ffmpeg_manager.py        Single source of truth for FFmpeg/FFprobe discovery and capability checks
  ffmpeg_utils.py          Safe subprocess execution, progress parsing, FFprobe JSON
  task_manager.py          ThreadPoolExecutor, cancellation, progress, bounded history
  task_store.py            Persistence contract for a future Redis/database task store
  downloader.py            yt-dlp downloader: MP4 video or MP3 audio only
  converter.py             Format/resolution/FPS/codec conversion
  compressor.py            CRF/bitrate compression
  cutter.py                Fast copy / accurate re-encode cutting
  subtitle_remover.py      Soft track removal + burned-in removal via inpainting
  subtitle_extractor.py    SRT/ASS/VTT extraction
  text_remover.py          Region-based OpenCV inpainting entry point
  inpaint_engine.py        Telea/Navier-Stokes, optical-flow mask tracking, temporal blending
  video_info.py            FFprobe metadata + thumbnail
templates/                 Jinja2 pages
static/                    CSS and vanilla JavaScript
tests/                     unittest smoke and regression suite
```

## FFmpeg integration

- Resolution order: configured directory → `FFMPEG_PATH`/`FFPROBE_PATH` → PATH → bundled tools directory.
- Path variables accept either a directory or a direct executable path.
- Every invocation uses list arguments with `shell=False`, timeout, captured stdout/stderr and return-code checks.
- `capabilities()` verifies required encoders, decoders and filters at runtime.
- FFprobe output is normalized into a single metadata structure used by all modules.

## Task model

States: `queued`, `running`, `completed`, `failed`, `cancelled`. Each task exposes ID, kind, label, progress, timestamps, result and error. Cancellation kills child processes. History is bounded in memory; uploads/outputs/temp are kept on disk and cleaned by policy.

## Downloader contract

Public API accepts only:

- `output_type = "mp4"` — video output, audio preserved when available.
- `output_type = "mp3"` — audio-only output.

Quality tiers are: `best`, `2160`, `1440`, `1080`, `720`, `480`, `360`, or any numeric height reported by the source. Every output is verified with FFprobe before completion.

## Security model

- Upload tokens are random; output filenames are validated against path traversal.
- URLs are checked against localhost/private IP ranges unless explicitly allowed for tests.
- No secrets are committed; `SECRET_KEY` comes from the environment or is generated at runtime.
- Error responses do not expose stack traces unless debug mode is enabled.
- Security headers are added to every response.

## Resource modes

`LOW RESOURCE`, `BALANCED` and `PERFORMANCE` control worker count and FFmpeg thread usage. The defaults favor stability on modest hardware.

## Web runtime and security

- Container runtime: Python 3.10 slim, FFmpeg/FFprobe from apt, Gunicorn `gthread` with one worker.
- `PORT` from the platform is honoured; local default is 10000 in containers.
- Single-admin authentication via `backend/auth.py`, PBKDF2-SHA256 password hashes, Flask signed sessions, CSRF tokens and basic rate limiting.
- `backend/storage.py` provides a local filesystem adapter and a single point to add object storage later.
- Health endpoint reports safe dependency status without exposing paths or secrets.

## Limitations

- No OCR, no AI model downloads.
- No DRM bypass, paywall or live-stream support.
- Local single-user application; no authentication or multi-tenancy.
- Inpainting is best-effort restoration, not perfect recovery.
