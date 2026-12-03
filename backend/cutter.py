"""Cut a clip out of a video, keeping the audio."""
from __future__ import annotations

from pathlib import Path

from backend import ffmpeg_utils as ff
from backend.task_manager import Task


def cut(
    task: Task,
    input_path: str,
    start: float | str,
    end: float | str,
    mode: str = "accurate",
    container: str = "mp4",
) -> dict:
    source = Path(input_path)
    if not source.exists():
        raise FileNotFoundError("Tệp đầu vào không tồn tại")
    start_s = ff.parse_time(start)
    end_s = ff.parse_time(end)
    if end_s <= start_s:
        raise ValueError("Thời điểm kết thúc phải lớn hơn thời điểm bắt đầu")
    mode = "copy" if str(mode).lower() == "copy" else "accurate"
    container = (container or "mp4").lower().lstrip(".")
    if container not in ("mp4", "mkv", "mov"):
        raise ValueError("Định dạng đầu ra không hợp lệ")

    task.update(2, "Đang đọc thông tin video…")
    duration = ff.video_duration(source)
    if duration and start_s >= duration:
        raise ValueError("Thời điểm bắt đầu vượt quá độ dài video")
    if duration:
        end_s = min(end_s, duration)
    clip_duration = end_s - start_s
    if clip_duration <= 0.05:
        raise ValueError("Đoạn cắt quá ngắn")

    out = ff.output_file(task, f"{source.stem}_cut", f".{container}")
    task.update(4, "Đang cắt video…")

    if mode == "copy":
        # Stream copy is fast but cuts at the nearest keyframe, so the clip can
        # start earlier and run longer than requested. Output-side seeking
        # (-ss after -i) would drop the whole video stream when no keyframe
        # falls inside the range, so keep the input-side seek.
        args = ["-ss", f"{start_s:.3f}", "-i", str(source), "-t", f"{clip_duration:.3f}",
                "-map", "0:v:0", "-map", "0:a?", "-c", "copy", "-avoid_negative_ts", "make_zero"]
    else:
        args = ["-i", str(source), "-ss", f"{start_s:.3f}", "-t", f"{clip_duration:.3f}",
                "-map", "0:v:0", "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast",
                "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"]

    if container in ("mp4", "mov"):
        args += ["-movflags", "+faststart"]
    args += [str(out)]

    ff.run_ffmpeg(task, args, duration=clip_duration, progress_message="Đang cắt…", start_percent=5, end_percent=99, cleanup_path=out)
    try:
        actual_duration = ff.video_duration(out)
    except ff.FFmpegError:
        actual_duration = 0.0
    entry = ff.file_entry(out, f"{source.stem}_cut.{container}")
    task.update(100, "Cắt video hoàn tất")
    return {
        "message": "Cắt video hoàn tất",
        "outputs": [entry],
        "start": start_s,
        "end": end_s,
        "duration": round(clip_duration, 2),
        # Copy mode cuts at the nearest keyframe, so the real clip can be
        # longer than requested. Expose it so the UI does not overstate.
        "actual_duration": round(actual_duration, 2) if actual_duration else None,
        "mode": mode,
    }
