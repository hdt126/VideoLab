"""Video converter using FFmpeg."""
from __future__ import annotations

from pathlib import Path

import config
from backend import ffmpeg_utils as ff
from backend.task_manager import Task


FORMATS = {
    "mp4": {"ext": ".mp4", "vcodec": "libx264", "acodec": "aac", "label": "MP4 (H.264 + AAC)"},
    "mkv": {"ext": ".mkv", "vcodec": "libx264", "acodec": "aac", "label": "MKV (H.264 + AAC)"},
    "mov": {"ext": ".mov", "vcodec": "libx264", "acodec": "aac", "label": "MOV (H.264 + AAC)"},
    "avi": {"ext": ".avi", "vcodec": "mpeg4", "acodec": "libmp3lame", "label": "AVI (MPEG-4 + MP3)"},
    "webm": {"ext": ".webm", "vcodec": "libvpx-vp9", "acodec": "libopus", "label": "WebM (VP9 + Opus)"},
}

RESOLUTIONS = {
    "source": None,
    "2160": 2160,
    "1440": 1440,
    "1080": 1080,
    "720": 720,
    "480": 480,
    "360": 360,
}

VALID_PRESETS = {"ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"}

# Quality presets used by the UI. They only change encoding parameters; user
# overrides supplied in the request always win.
PROFILES = {
    "original": {"crf": 18, "preset": "medium", "resolution": "source", "fps": "source"},
    "high": {"crf": 18, "preset": "slow", "resolution": "source", "fps": "source"},
    "balanced": {"crf": 23, "preset": "medium", "resolution": "source", "fps": "source"},
    "small": {"crf": 28, "preset": "veryfast", "resolution": "720", "fps": "source"},
    "web": {"crf": 23, "preset": "medium", "resolution": "1080", "fps": "30"},
    "mobile": {"crf": 26, "preset": "veryfast", "resolution": "720", "fps": "30"},
}


def _scale_filter(resolution: str) -> str | None:
    resolution = str(resolution or "source")
    if resolution in ("source", "", "none"):
        return None
    if resolution in RESOLUTIONS:
        height = RESOLUTIONS[resolution]
        return f"scale=-2:{height}:flags=lanczos"
    if "x" in resolution.lower():
        try:
            w, h = resolution.lower().split("x", 1)
            w, h = int(w), int(h)
            if w > 0 and h > 0:
                return f"scale={ff.even(w)}:{ff.even(h)}:flags=lanczos"
        except ValueError:
            pass
    raise ValueError("Độ phân giải không hợp lệ. Dùng source, 1080, 720… hoặc 1280x720.")


def convert(
    task: Task,
    input_path: str,
    fmt: str = "mp4",
    resolution: str = "source",
    fps: str = "source",
    video_bitrate: str | int | None = None,
    crf: int | None = None,
    preset: str | None = None,
    audio_mode: str = "encode",
    audio_bitrate: str | None = None,
) -> dict:
    fmt = (fmt or "mp4").lower().lstrip(".")
    if fmt not in FORMATS:
        raise ValueError(f"Định dạng không hỗ trợ: {fmt}")
    settings = config.load_settings()
    crf = int(crf if crf is not None else settings["default_crf"])
    crf = max(0, min(51, crf))
    preset = preset if preset in VALID_PRESETS else settings["default_preset"]
    audio_bitrate = str(audio_bitrate or settings["audio_bitrate"])
    if audio_bitrate.isdigit():
        audio_bitrate += "k"

    source = Path(input_path)
    if not source.exists():
        raise FileNotFoundError("Tệp đầu vào không tồn tại")

    task.update(2, "Đang phân tích video…")
    info = ff.probe_json(source)
    duration = float((info.get("format") or {}).get("duration") or 0)
    has_audio = any(s.get("codec_type") == "audio" for s in info.get("streams", []))
    if not any(s.get("codec_type") == "video" for s in info.get("streams", [])):
        raise ValueError("Tệp đầu vào không chứa luồng video")

    target = FORMATS[fmt]
    out = ff.output_file(task, f"{source.stem}_converted", target["ext"])
    task.update(4, f"Đang chuyển đổi sang {fmt.upper()}…")

    args: list[str] = ["-i", str(source), "-map", "0:v:0"]
    if has_audio:
        args += ["-map", "0:a:0"]
    args += ["-sn", "-map_metadata", "0"]

    filters: list[str] = []
    scale = _scale_filter(resolution)
    if scale:
        filters.append(scale)
    if filters:
        args += ["-vf", ",".join(filters)]

    if fps not in ("source", "", None):
        try:
            fps_value = float(fps)
            if not (1 <= fps_value <= 240):
                raise ValueError
            args += ["-r", f"{fps_value:g}"]
        except (TypeError, ValueError):
            raise ValueError("FPS không hợp lệ")

    if target["vcodec"] == "libvpx-vp9":
        args += ["-c:v", "libvpx-vp9", "-row-mt", "1", "-cpu-used", "4", "-deadline", "good"]
        if video_bitrate:
            args += ["-b:v", _bitrate(video_bitrate)]
        else:
            args += ["-crf", str(min(63, max(4, crf + 10))), "-b:v", "0"]
    else:
        args += ["-c:v", target["vcodec"], "-preset", preset, "-pix_fmt", "yuv420p"]
        if target["vcodec"] == "mpeg4":
            args += ["-q:v", "3" if crf <= 22 else "5"]
        if video_bitrate:
            bitrate = _bitrate(video_bitrate)
            args += ["-b:v", bitrate, "-maxrate", bitrate, "-bufsize", _double_bitrate(video_bitrate)]
        else:
            args += ["-crf", str(crf)]

    if has_audio:
        if audio_mode == "mute":
            args += ["-an"]
        elif audio_mode == "copy" and fmt not in ("webm", "avi"):
            args += ["-c:a", "copy"]
        else:
            args += ["-c:a", target["acodec"]]
            if target["acodec"] != "libopus":
                args += ["-b:a", audio_bitrate]
            else:
                args += ["-b:a", "160k"]
    else:
        args += ["-an"]

    if fmt in ("mp4", "mov"):
        args += ["-movflags", "+faststart"]
    args += [str(out)]

    ff.run_ffmpeg(task, args, duration=duration, progress_message="Đang chuyển đổi…", start_percent=5, end_percent=99, cleanup_path=out)

    entry = ff.file_entry(out, f"{source.stem}.{fmt}")
    task.update(100, "Chuyển đổi hoàn tất")
    return {
        "message": "Chuyển đổi hoàn tất",
        "outputs": [entry],
        "input_size": source.stat().st_size,
        "output_size": entry["size"],
        "format": fmt,
        "info": {
            "resolution": resolution,
            "fps": fps,
            "bitrate": video_bitrate or "auto",
        },
    }


def _bitrate(value) -> str:
    text = str(value).strip().lower().replace("kbps", "").replace("k", "").strip()
    try:
        number = float(text)
    except ValueError:
        raise ValueError("Bitrate không hợp lệ")
    if number < 50 or number > 200_000:
        raise ValueError("Bitrate phải nằm trong khoảng 50 – 200000 kbps")
    return f"{int(number)}k"


def _double_bitrate(value) -> str:
    base = int(_bitrate(value).rstrip("k"))
    return f"{base * 2}k"
