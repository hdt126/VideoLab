"""Video compressor built on FFmpeg CRF encoding."""
from __future__ import annotations

from pathlib import Path

import config
from backend import ffmpeg_manager, ffmpeg_utils as ff
from backend.task_manager import Task

QUALITY_LEVELS = {
    "light": {"crf": 23, "preset": "medium", "label": "Nhẹ – chất lượng cao"},
    "balanced": {"crf": 27, "preset": "fast", "label": "Cân bằng"},
    "strong": {"crf": 31, "preset": "fast", "label": "Nén mạnh"},
    "extreme": {"crf": 34, "preset": "veryfast", "label": "Nén tối đa"},
}

RESOLUTIONS = {"source": None, "1080": 1080, "720": 720, "480": 480, "360": 360}


def compress(
    task: Task,
    input_path: str,
    quality: str = "balanced",
    resolution: str = "source",
    audio_bitrate: str = "128k",
    custom_crf: int | None = None,
    preset: str | None = None,
    vcodec: str = "libx264",
    video_bitrate: str | None = None,
) -> dict:
    source = Path(input_path)
    if not source.exists():
        raise FileNotFoundError("Tệp đầu vào không tồn tại")
    quality = (quality or "balanced").lower()
    if quality not in QUALITY_LEVELS:
        raise ValueError("Mức nén không hợp lệ")
    level = QUALITY_LEVELS[quality]
    crf = int(custom_crf) if custom_crf is not None else level["crf"]
    crf = max(0, min(51, crf))
    preset = preset or level["preset"]
    vcodec = (vcodec or "libx264").lower()
    if vcodec not in ("libx264", "libx265"):
        raise ValueError("Codec không được hỗ trợ cho Compressor (chọn H.264 hoặc H.265)")
    if not ffmpeg_manager.has_encoder(vcodec):
        raise RuntimeError(f"FFmpeg không hỗ trợ encoder {vcodec}")
    audio_bitrate = str(audio_bitrate or "128k")
    if audio_bitrate.isdigit():
        audio_bitrate += "k"

    task.update(2, "Đang phân tích video…")
    info = ff.probe_json(source)
    duration = float((info.get("format") or {}).get("duration") or 0)
    has_audio = any(s.get("codec_type") == "audio" for s in info.get("streams", []))
    if not any(s.get("codec_type") == "video" for s in info.get("streams", [])):
        raise ValueError("Tệp đầu vào không chứa luồng video")

    out = ff.output_file(task, f"{source.stem}_compressed", ".mp4")
    args = ["-i", str(source), "-map", "0:v:0"]
    if has_audio:
        args += ["-map", "0:a:0"]
    args += ["-sn", "-map_metadata", "0", "-c:v", vcodec, "-preset", preset]
    if video_bitrate:
        text = str(video_bitrate).strip().lower().replace("kbps", "").replace("k", "")
        try:
            kbps = int(float(text))
        except ValueError as exc:
            raise ValueError("Bitrate không hợp lệ") from exc
        if not (50 <= kbps <= 200000):
            raise ValueError("Bitrate phải nằm trong khoảng 50 – 200000 kbps")
        args += ["-b:v", f"{kbps}k", "-maxrate", f"{kbps}k", "-bufsize", f"{kbps * 2}k"]
    else:
        args += ["-crf", str(crf)]
    args += ["-pix_fmt", "yuv420p"]

    height = RESOLUTIONS.get(str(resolution), "invalid")
    if height == "invalid":
        raise ValueError("Độ phân giải không hợp lệ")
    if height:
        args += ["-vf", f"scale=-2:{height}:flags=lanczos"]

    if has_audio:
        args += ["-c:a", "aac", "-b:a", audio_bitrate, "-ac", "2"]
    else:
        args += ["-an"]
    args += ["-movflags", "+faststart", str(out)]

    task.update(4, "Đang nén video…")
    ff.run_ffmpeg(task, args, duration=duration, progress_message="Đang nén…", start_percent=5, end_percent=99, cleanup_path=out)

    before = source.stat().st_size
    after = out.stat().st_size
    savings = 0.0
    if before > 0:
        savings = max(0.0, (before - after) / before * 100)
    entry = ff.file_entry(out, f"{source.stem}_compressed.mp4")
    task.update(100, "Nén hoàn tất")
    return {
        "message": "Nén hoàn tất",
        "outputs": [entry],
        "before_size": before,
        "after_size": after,
        "before_human": ff.human_size(before),
        "after_human": ff.human_size(after),
        "savings_percent": round(savings, 1),
        "crf": crf,
        "codec": vcodec,
        "bitrate": video_bitrate or None,
        "quality": quality,
    }
