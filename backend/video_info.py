"""Media inspection built on FFprobe."""
from __future__ import annotations

import base64
import subprocess
from pathlib import Path

from backend import ffmpeg_manager, ffmpeg_utils as ff


BITMAP_SUBTITLE_CODECS = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub", "dvb_teletext"}
TEXT_SUBTITLE_CODECS = {"subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text", "microdvd", "subviewer", "sami"}


def _int(value, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _fps(stream: dict) -> float:
    for key in ("avg_frame_rate", "r_frame_rate"):
        value = ff._fraction(stream.get(key))
        if value and 0.1 < value < 1000:
            return round(value, 3)
    return 0.0


def subtitle_streams(path: str | Path) -> list[dict]:
    data = ff.probe_json(path)
    result: list[dict] = []
    subtitle_index = 0
    for stream in data.get("streams", []):
        if stream.get("codec_type") != "subtitle":
            continue
        tags = stream.get("tags") or {}
        codec = (stream.get("codec_name") or "unknown").lower()
        result.append({
            "relative_index": subtitle_index,
            "stream_index": stream.get("index"),
            "codec": codec,
            "language": tags.get("language") or "und",
            "title": tags.get("title") or "",
            "forced": bool((stream.get("disposition") or {}).get("forced")),
            "default": bool((stream.get("disposition") or {}).get("default")),
            "bitmap": codec in BITMAP_SUBTITLE_CODECS,
            "text": codec not in BITMAP_SUBTITLE_CODECS,
        })
        subtitle_index += 1
    return result


def analyze(path: str | Path) -> dict:
    path = Path(path)
    data = ff.probe_json(path)
    fmt = data.get("format") or {}
    streams = data.get("streams") or []

    duration = _float(fmt.get("duration"))
    if duration <= 0:
        duration = max((_float(s.get("duration")) for s in streams), default=0.0)

    video_streams = [s for s in streams if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")]
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
    subs = subtitle_streams(path)

    primary = video_streams[0] if video_streams else None
    rotation = 0
    if primary:
        for side in primary.get("side_data_list") or []:
            if "rotation" in side:
                rotation = _int(side.get("rotation"))
        if not rotation:
            rotation = _int((primary.get("tags") or {}).get("rotate"))

    width = _int(primary.get("width")) if primary else 0
    height = _int(primary.get("height")) if primary else 0
    display_w, display_h = (height, width) if abs(rotation) % 180 == 90 else (width, height)

    format_bitrate = _int(fmt.get("bit_rate"))
    video_bitrate = _int(primary.get("bit_rate")) if primary else 0

    result = {
        "name": path.name,
        "size": path.stat().st_size if path.exists() else 0,
        "size_human": ff.human_size(path.stat().st_size if path.exists() else 0),
        "format": fmt.get("format_name") or "unknown",
        "format_long": fmt.get("format_long_name") or "",
        "duration": round(duration, 3),
        "duration_human": ff.format_time(duration),
        "bitrate": format_bitrate,
        "bitrate_human": f"{format_bitrate / 1000:.0f} kbps" if format_bitrate else "—",
        "has_video": bool(primary),
        "has_audio": bool(audio_streams),
        "video": None,
        "audio": [],
        "subtitles": subs,
        "chapters": len(data.get("chapters") or []),
        "stream_count": len(streams),
        "rotation": rotation,
    }

    if primary:
        fps = _fps(primary)
        result["video"] = {
            "codec": primary.get("codec_name") or "unknown",
            "profile": primary.get("profile") or "",
            "width": width,
            "height": height,
            "display_width": display_w,
            "display_height": display_h,
            "resolution": f"{display_w}×{display_h}" if width else "—",
            "fps": fps,
            "fps_human": f"{fps:.3f}".rstrip("0").rstrip(".") if fps else "—",
            "bitrate": video_bitrate,
            "bitrate_human": f"{video_bitrate / 1000:.0f} kbps" if video_bitrate else "—",
            "pix_fmt": primary.get("pix_fmt") or "—",
            "frames": _int(primary.get("nb_frames")),
            "color_space": primary.get("color_space") or "—",
            "rotation": rotation,
        }

    for stream in audio_streams:
        tags = stream.get("tags") or {}
        bitrate = _int(stream.get("bit_rate"))
        result["audio"].append({
            "codec": stream.get("codec_name") or "unknown",
            "channels": _int(stream.get("channels")),
            "channel_layout": stream.get("channel_layout") or "",
            "sample_rate": _int(stream.get("sample_rate")),
            "bitrate": bitrate,
            "bitrate_human": f"{bitrate / 1000:.0f} kbps" if bitrate else "—",
            "language": tags.get("language") or "und",
            "title": tags.get("title") or "",
        })

    return result


def quick_duration(path: str | Path) -> float:
    try:
        return ff.video_duration(path)
    except ff.FFmpegError:
        return 0.0


def thumbnail(path: str | Path, timestamp: float = 0.5) -> dict:
    """Generate a small JPEG thumbnail as a data URI (no temp file)."""
    source = Path(path)
    if not source.exists():
        raise FileNotFoundError("Tệp đầu vào không tồn tại")
    cmd = [
        ffmpeg_manager.require_ffmpeg(), "-hide_banner", "-loglevel", "error",
        "-ss", f"{max(0.0, float(timestamp)):.3f}", "-i", str(source),
        "-frames:v", "1", "-vf", "scale=320:-2", "-q:v", "5",
        "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1",
    ]
    proc = subprocess.run(
        cmd, capture_output=True, timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode != 0 or not proc.stdout:
        raise ff.FFmpegError("Không tạo được thumbnail")
    return {
        "thumbnail": "data:image/jpeg;base64," + base64.b64encode(proc.stdout).decode("ascii"),
        "time": timestamp,
    }
