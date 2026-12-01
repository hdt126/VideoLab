"""VideoLab configuration and shared paths."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
OUTPUT_DIR = BASE_DIR / "outputs"
TEMP_DIR = BASE_DIR / "temp"
LOG_DIR = BASE_DIR / "logs"
INSTANCE_DIR = BASE_DIR / "instance"
TOOLS_DIR = BASE_DIR / "tools"
STATIC_DIR = BASE_DIR / "static"
TEMPLATE_DIR = BASE_DIR / "templates"
SETTINGS_FILE = BASE_DIR / "settings.json"

for _dir in (UPLOAD_DIR, OUTPUT_DIR, TEMP_DIR, LOG_DIR, INSTANCE_DIR, TOOLS_DIR, STATIC_DIR / "assets"):
    _dir.mkdir(parents=True, exist_ok=True)

# Upload limit (bytes). Large videos are supported but the browser/server needs
# enough memory to stream them; 12 GB is a practical ceiling for a desktop app.
MAX_CONTENT_LENGTH = 12 * 1024 * 1024 * 1024

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".ts", ".flv", ".wmv", ".mpg", ".mpeg", ".3gp"}
AUDIO_EXTENSIONS = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus"}
SUBTITLE_EXTENSIONS = {".srt", ".ass", ".vtt", ".ssa"}

DEFAULT_SETTINGS = {
    "max_workers": 2,
    "default_crf": 20,
    "default_preset": "medium",
    "audio_bitrate": "192k",
    "cleanup_hours": 24,
    "output_retention_hours": 168,
    "ffmpeg_dir": "",
    "port": 5000,
    "open_browser": True,
    "resource_mode": "balanced",
    "cpu_threads": 0,
    "max_upload_mb": 12288,
    "log_retention_hours": 168,
    "allow_local_urls": False,
}

_settings_cache: dict | None = None


def load_settings() -> dict:
    global _settings_cache
    if _settings_cache is not None:
        return dict(_settings_cache)
    data = dict(DEFAULT_SETTINGS)
    try:
        if SETTINGS_FILE.exists():
            with open(SETTINGS_FILE, "r", encoding="utf-8") as fh:
                stored = json.load(fh)
            if isinstance(stored, dict):
                data.update({k: v for k, v in stored.items() if k in DEFAULT_SETTINGS})
    except (OSError, ValueError):
        pass
    _settings_cache = data
    return dict(data)


def save_settings(values: dict) -> dict:
    global _settings_cache
    current = load_settings()
    for key in DEFAULT_SETTINGS:
        if key in values:
            current[key] = values[key]
    # Validate a few values so a bad settings.json cannot break the app.
    try:
        current["max_workers"] = max(1, min(8, int(current["max_workers"])))
    except (TypeError, ValueError):
        current["max_workers"] = DEFAULT_SETTINGS["max_workers"]
    try:
        current["default_crf"] = max(0, min(51, int(current["default_crf"])))
    except (TypeError, ValueError):
        current["default_crf"] = DEFAULT_SETTINGS["default_crf"]
    try:
        current["cleanup_hours"] = max(0, min(24 * 30, int(current["cleanup_hours"])))
    except (TypeError, ValueError):
        current["cleanup_hours"] = DEFAULT_SETTINGS["cleanup_hours"]
    try:
        current["output_retention_hours"] = max(1, min(24 * 90, int(current.get("output_retention_hours", 168))))
    except (TypeError, ValueError):
        current["output_retention_hours"] = DEFAULT_SETTINGS["output_retention_hours"]
    if current["default_preset"] not in {
        "ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"
    }:
        current["default_preset"] = DEFAULT_SETTINGS["default_preset"]
    try:
        current["port"] = max(1024, min(65535, int(current["port"])))
    except (TypeError, ValueError):
        current["port"] = DEFAULT_SETTINGS["port"]
    current["open_browser"] = bool(current.get("open_browser", True))
    current["ffmpeg_dir"] = str(current.get("ffmpeg_dir") or "").strip()
    mode = str(current.get("resource_mode") or "balanced").lower()
    current["resource_mode"] = mode if mode in ("low", "balanced", "performance") else "balanced"
    try:
        current["cpu_threads"] = max(0, min(32, int(current.get("cpu_threads", 0))))
    except (TypeError, ValueError):
        current["cpu_threads"] = 0
    try:
        current["max_upload_mb"] = max(64, min(12288, int(current.get("max_upload_mb", 12288))))
    except (TypeError, ValueError):
        current["max_upload_mb"] = 12288
    try:
        current["log_retention_hours"] = max(0, min(24 * 90, int(current.get("log_retention_hours", 168))))
    except (TypeError, ValueError):
        current["log_retention_hours"] = 168
    current["allow_local_urls"] = bool(current.get("allow_local_urls", False))
    with open(SETTINGS_FILE, "w", encoding="utf-8") as fh:
        json.dump(current, fh, indent=2, ensure_ascii=False)
    _settings_cache = current
    return dict(current)


def _candidate_ffmpeg_dirs() -> list[Path]:
    dirs: list[Path] = []
    override = str(load_settings().get("ffmpeg_dir") or "").strip()
    if override:
        p = Path(override).expanduser()
        dirs.append(p)
        dirs.append(p / "bin")
    dirs.append(TOOLS_DIR / "ffmpeg" / "bin")
    if TOOLS_DIR.exists():
        dirs.extend(sorted(TOOLS_DIR.glob("ffmpeg*/bin")))
        dirs.extend(sorted(TOOLS_DIR.glob("ffmpeg/**/bin")))
    return dirs


def _find_binary(name: str) -> str | None:
    exe = f"{name}.exe" if os.name == "nt" else name
    for directory in _candidate_ffmpeg_dirs():
        candidate = directory / exe
        if candidate.is_file():
            return str(candidate)
    found = shutil.which(name)
    return found


_ffmpeg_path: str | None = None
_ffprobe_path: str | None = None
_looked_up = False


def ffmpeg_path() -> str | None:
    global _ffmpeg_path, _ffprobe_path, _looked_up
    if not _looked_up:
        _ffmpeg_path = _find_binary("ffmpeg")
        _ffprobe_path = _find_binary("ffprobe")
        _looked_up = True
    return _ffmpeg_path


def ffprobe_path() -> str | None:
    ffmpeg_path()
    return _ffprobe_path


def refresh_tools() -> None:
    global _looked_up
    _looked_up = False
    ffmpeg_path()


def ffmpeg_dir() -> str | None:
    exe = ffmpeg_path()
    return str(Path(exe).parent) if exe else None


def settings_public() -> dict:
    return load_settings()


def cleanup_temp(hours: int | None = None) -> int:
    """Delete stale files in temp/. Returns the number of removed entries."""
    import time

    hours = load_settings()["cleanup_hours"] if hours is None else hours
    if hours <= 0:
        return 0
    cutoff = time.time() - hours * 3600
    removed = 0
    for entry in TEMP_DIR.iterdir():
        if entry.name == ".gitkeep":
            continue
        try:
            if entry.stat().st_mtime < cutoff:
                if entry.is_dir():
                    shutil.rmtree(entry, ignore_errors=True)
                else:
                    entry.unlink(missing_ok=True)
                removed += 1
        except OSError:
            continue
    return removed


def _env_int(name: str) -> int:
    try:
        return max(0, int(os.environ.get(name) or 0))
    except (TypeError, ValueError):
        return 0


def cloud_worker_cap() -> int:
    """Hard concurrency cap supplied by the hosting platform."""
    return _env_int("VIDEOLAB_MAX_WORKERS")


def cloud_upload_cap_mb() -> int:
    """Hard upload cap supplied by the hosting platform."""
    return _env_int("VIDEOLAB_MAX_UPLOAD_MB")


def is_cloud() -> bool:
    return bool(cloud_worker_cap() or cloud_upload_cap_mb() or os.environ.get("VIDEOLAB_CLOUD") == "1")


def max_upload_bytes() -> int:
    """Configurable upload limit in bytes, capped by cloud limits."""
    try:
        mb = int(load_settings().get("max_upload_mb", 12288))
    except (TypeError, ValueError):
        mb = 12288
    cap = cloud_upload_cap_mb()
    if cap:
        mb = min(mb, cap)
    return max(1, mb) * 1024 * 1024


def resource_limits() -> dict:
    """Effective resource settings for FFmpeg subprocesses and task workers."""
    settings = load_settings()
    mode = settings.get("resource_mode", "balanced")
    threads = int(settings.get("cpu_threads") or 0)
    workers = int(settings.get("max_workers") or 2)
    if mode == "low":
        workers = min(workers, 1)
        threads = threads or 1
    elif mode == "performance":
        threads = threads or 0
    else:  # balanced
        threads = threads or 2
        workers = min(workers, 2)
    worker_cap = cloud_worker_cap()
    if worker_cap:
        workers = min(workers, worker_cap)
        threads = threads or 1
    workers = max(1, min(8, workers))
    pending_cap = _env_int("VIDEOLAB_MAX_PENDING_TASKS")
    return {
        "mode": mode,
        "cpu_threads": threads,
        "max_workers": workers,
        "max_pending_tasks": pending_cap or max(5, workers * 10),
        "max_upload_bytes": max_upload_bytes(),
        "log_retention_hours": int(settings.get("log_retention_hours") or 168),
        "cloud": is_cloud(),
    }


def allow_local_urls() -> bool:
    """Local URLs are disabled by default; tests can opt in via env var."""
    return bool(load_settings().get("allow_local_urls")) or os.environ.get("VIDEOLAB_ALLOW_LOCALHOST") == "1"
