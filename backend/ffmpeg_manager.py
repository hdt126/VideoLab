"""Centralized FFmpeg / FFprobe discovery, validation and capability checks.

This module is the single source of truth for locating FFmpeg executables.
Resolution order:

1. Explicit configuration in Settings (``ffmpeg_dir``).
2. Environment variables ``FFMPEG_PATH`` / ``FFPROBE_PATH``.
3. OS PATH (``shutil.which``) and VideoLab's bundled ``tools/ffmpeg`` fallback.

A path value may point either directly to the executable or to a directory
containing it (the directory itself or its ``bin`` subfolder is checked).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
from pathlib import Path

import config

_REQUIRED_ENCODERS = {
    "libx264", "libx265", "mpeg4", "libvpx", "libvpx-vp9", "libaom-av1",
    "aac", "libmp3lame", "libopus", "libvorbis", "flac", "pcm_s16le",
}
_REQUIRED_DECODERS = {"h264", "hevc", "mpeg4", "vp8", "vp9", "av1", "aac", "mp3", "opus", "vorbis", "flac", "pcm_s16le"}
_REQUIRED_FILTERS = {"scale", "crop", "fps", "overlay", "subtitles", "drawtext", "delogo", "concat", "volume", "loudnorm"}

_EXE = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
_PROBE_EXE = "ffprobe.exe" if os.name == "nt" else "ffprobe"

_lock = threading.Lock()
_cache: dict = {"ffmpeg": None, "ffprobe": None, "version": {}, "capabilities": None, "validated": False}


class FFmpegNotAvailable(RuntimeError):
    """Raised when a required FFmpeg executable cannot be used."""


def _install_hint() -> str:
    if os.name == "nt":
        return (
            "Đặt ffmpeg.exe và ffprobe.exe vào tools\\ffmpeg\\bin trong thư mục VideoLab, "
            "hoặc đặt FFMPEG_PATH / FFPROBE_PATH tới file/thư mục chứa executable, "
            "hoặc cài FFmpeg và thêm vào PATH. Không cần cài lại Python."
        )
    return (
        "Cài FFmpeg qua package manager (vd: apt-get install -y ffmpeg), "
        "hoặc đặt FFMPEG_PATH / FFPROBE_PATH tới executable, hoặc cấu hình ffmpeg_dir trong Settings."
    )


def _expand_path(value: str | os.PathLike | None, exe_name: str) -> list[str]:
    if not value:
        return []
    text = str(value).strip().strip('"')
    if not text:
        return []
    p = Path(text).expanduser()
    candidates: list[Path] = []
    if p.is_file():
        candidates.append(p)
    elif p.is_dir():
        candidates.extend([p / exe_name, p / "bin" / exe_name])
    else:
        # Tolerate a typo-free path that does not exist yet: still test both forms.
        candidates.extend([p, p / exe_name])
    seen: set[str] = set()
    result: list[str] = []
    for candidate in candidates:
        key = str(candidate)
        if key not in seen:
            seen.add(key)
            result.append(key)
    return result


def _candidates(kind: str) -> list[str]:
    exe = _EXE if kind == "ffmpeg" else _PROBE_EXE
    env_name = "FFMPEG_PATH" if kind == "ffmpeg" else "FFPROBE_PATH"
    ordered: list[str] = []
    # 1. Settings first (explicit user configuration wins).
    try:
        configured = (config.load_settings().get("ffmpeg_dir") or "").strip()
    except Exception:
        configured = ""
    # ffmpeg_dir is a directory that must serve BOTH binaries.
    if configured:
        ordered.extend(_expand_path(configured, exe))
    # 2. Environment variables (directory or direct file).
    env_value = os.environ.get(env_name)
    if env_value:
        ordered.extend(_expand_path(env_value, exe))
    # If FFMPEG_PATH is a directory, ffprobe can still be inferred from it.
    if kind == "ffprobe" and env_value:
        ordered.extend(_expand_path(env_value, "ffprobe.exe" if os.name == "nt" else "ffprobe"))
    # 3. VideoLab discovery (tools/ffmpeg + config dir) and OS PATH.
    discovered = config.ffmpeg_path() if kind == "ffmpeg" else config.ffprobe_path()
    if discovered:
        ordered.append(str(discovered))
    found = shutil.which("ffmpeg" if kind == "ffmpeg" else "ffprobe")
    if found:
        ordered.append(found)
    seen: set[str] = set()
    result: list[str] = []
    for item in ordered:
        key = str(Path(item).resolve()) if Path(item).exists() else item
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


def _executable(path: str) -> bool:
    try:
        p = Path(path)
        return p.is_file() and os.access(str(p), os.X_OK)
    except OSError:
        return False


def _resolve(kind: str, refresh: bool = False) -> str | None:
    with _lock:
        if refresh:
            _cache[kind] = None
        if _cache[kind] and _executable(_cache[kind]):
            return _cache[kind]
        for candidate in _candidates(kind):
            if _executable(candidate):
                _cache[kind] = candidate
                return candidate
        _cache[kind] = None
        return None


def resolve_ffmpeg(refresh: bool = False) -> str | None:
    return _resolve("ffmpeg", refresh)


def resolve_ffprobe(refresh: bool = False) -> str | None:
    return _resolve("ffprobe", refresh)


def ffmpeg_dir() -> str | None:
    exe = resolve_ffmpeg()
    return str(Path(exe).parent) if exe else None


def refresh() -> None:
    with _lock:
        _cache.update({"ffmpeg": None, "ffprobe": None, "version": {}, "capabilities": None, "validated": False})
    config.refresh_tools()


def _run_version(exe: str | None) -> dict:
    if not exe:
        return {"available": False, "path": None, "version": None, "error": "Không tìm thấy executable"}
    try:
        proc = subprocess.run(
            [exe, "-version"], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as exc:  # noqa: BLE001 - surfaced as structured info
        return {"available": False, "path": exe, "version": None, "error": str(exc)}
    first = (proc.stdout or "").splitlines()
    return {
        "available": proc.returncode == 0,
        "path": exe,
        "version": first[0].strip() if first else None,
        "error": None if proc.returncode == 0 else (proc.stderr or "").strip()[:300],
    }


def check_ffmpeg() -> dict:
    exe = resolve_ffmpeg()
    cached = _cache["version"].get("ffmpeg")
    if cached and cached.get("path") == exe:
        return dict(cached)
    info = _run_version(exe)
    _cache["version"]["ffmpeg"] = info
    return dict(info)


def check_ffprobe() -> dict:
    exe = resolve_ffprobe()
    cached = _cache["version"].get("ffprobe")
    if cached and cached.get("path") == exe:
        return dict(cached)
    info = _run_version(exe)
    _cache["version"]["ffprobe"] = info
    return dict(info)


def require_ffmpeg() -> str:
    info = check_ffmpeg()
    if not info.get("available"):
        raise FFmpegNotAvailable("Không tìm thấy FFmpeg có thể thực thi. " + _install_hint())
    return str(info["path"])


def require_ffprobe() -> str:
    info = check_ffprobe()
    if not info.get("available"):
        raise FFmpegNotAvailable("Không tìm thấy FFprobe có thể thực thi. " + _install_hint())
    return str(info["path"])


def _parse_names(text: str, header_marker: str) -> set[str]:
    names: set[str] = set()
    started = False
    for line in text.splitlines():
        if not started:
            if line.strip().startswith(header_marker):
                started = True
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        parts = stripped.split()
        if len(parts) >= 2:
            names.add(parts[1])
    return names


def capabilities(refresh: bool = False) -> dict:
    """Return encoder/decoder/filter availability. Never raises."""
    with _lock:
        if _cache["capabilities"] is not None and not refresh:
            return dict(_cache["capabilities"])
    exe = resolve_ffmpeg()
    result: dict = {
        "ffmpeg_available": False,
        "ffprobe_available": bool(resolve_ffprobe()),
        "encoders": [], "decoders": [], "filters": [],
        "missing_encoders": sorted(_REQUIRED_ENCODERS),
        "missing_decoders": sorted(_REQUIRED_DECODERS),
        "missing_filters": sorted(_REQUIRED_FILTERS),
        "ok": False,
    }
    if not exe:
        _cache["capabilities"] = result
        return dict(result)
    def list_section(flag: str, marker: str) -> set[str]:
        proc = subprocess.run(
            [exe, "-hide_banner", flag],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or f"FFmpeg {flag} failed").strip()[:300])
        return _parse_names(proc.stdout or "", marker)

    try:
        encoders = list_section("-encoders", "Encoders:")
        decoders = list_section("-decoders", "Decoders:")
        filters = list_section("-filters", "Filters:")
    except Exception as exc:  # noqa: BLE001
        result["error"] = str(exc)
        _cache["capabilities"] = result
        return dict(result)
    missing_enc = sorted(_REQUIRED_ENCODERS - encoders)
    missing_dec = sorted(_REQUIRED_DECODERS - decoders)
    missing_flt = sorted(_REQUIRED_FILTERS - filters)
    result.update({
        "ffmpeg_available": True,
        "encoders": sorted(encoders),
        "decoders": sorted(decoders),
        "filters": sorted(filters),
        "missing_encoders": missing_enc,
        "missing_decoders": missing_dec,
        "missing_filters": missing_flt,
        "ok": not (missing_enc or missing_dec or missing_flt),
    })
    _cache["capabilities"] = result
    return dict(result)


def has_encoder(name: str) -> bool:
    return name in capabilities().get("encoders", [])


def has_decoder(name: str) -> bool:
    return name in capabilities().get("decoders", [])


def has_filter(name: str) -> bool:
    return name in capabilities().get("filters", [])


def require_encoder(name: str) -> None:
    if not has_encoder(name):
        raise FFmpegNotAvailable(
            f"FFmpeg không có encoder '{name}'. " + _install_hint()
        )


def required_available() -> bool:
    return capabilities().get("ok", False)


def startup_status() -> dict:
    """Structured status for logs and /api/status."""
    ffmpeg_info = check_ffmpeg()
    ffprobe_info = check_ffprobe()
    caps = capabilities()
    return {
        "ffmpeg": ffmpeg_info,
        "ffprobe": ffprobe_info,
        "capabilities": caps,
        "sources": {
            "FFMPEG_PATH": os.environ.get("FFMPEG_PATH"),
            "FFPROBE_PATH": os.environ.get("FFPROBE_PATH"),
            "configured_dir": (config.load_settings().get("ffmpeg_dir") or "").strip(),
        },
        "ready": bool(ffmpeg_info.get("available") and ffprobe_info.get("available")),
        "hint": None if ffmpeg_info.get("available") and ffprobe_info.get("available") else _install_hint(),
    }
