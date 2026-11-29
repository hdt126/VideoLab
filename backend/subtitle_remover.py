"""Subtitle Remover.

* Soft/track subtitles: dropped from the container with FFmpeg stream mapping.
* Hard/burned-in subtitles: removed with the OpenCV inpainting engine.
"""
from __future__ import annotations

from pathlib import Path

from backend import ffmpeg_utils as ff
from backend import inpaint_engine
from backend import video_info
from backend.task_manager import Task


def list_tracks(input_path: str) -> list[dict]:
    return video_info.subtitle_streams(input_path)


def remove_tracks(task: Task, input_path: str, relative_indices: list[int], container: str = "mkv") -> dict:
    source = Path(input_path)
    if not source.exists():
        raise FileNotFoundError("Tệp đầu vào không tồn tại")
    tracks = video_info.subtitle_streams(source)
    if not tracks:
        raise ValueError("Video không có phụ đề dạng track")
    valid = {t["relative_index"] for t in tracks}
    indices = sorted({int(i) for i in relative_indices if int(i) in valid})
    if not indices:
        raise ValueError("Hãy chọn ít nhất một track phụ đề cần xóa")

    container = (container or "mkv").lower().lstrip(".")
    if container not in ("mkv", "mp4", "mov"):
        raise ValueError("Định dạng đầu ra không hợp lệ")
    # MP4 cannot store some subtitle/attachment streams; MKV is the safe default.
    if container in ("mp4", "mov") and any(t["codec"] in ("hdmv_pgs_subtitle", "dvd_subtitle", "ass", "ssa") for t in tracks):
        container = "mkv"

    out = ff.output_file(task, f"{source.stem}_nosubs", f".{container}")
    task.update(5, "Đang loại bỏ track phụ đề…")
    duration = ff.video_duration(source)
    args = ["-i", str(source), "-map", "0"]
    for index in indices:
        args += ["-map", f"-0:s:{index}"]
    args += ["-c", "copy"]
    if container in ("mp4", "mov"):
        args += ["-movflags", "+faststart"]
    args += [str(out)]

    ff.run_ffmpeg(task, args, duration=duration, progress_message="Đang loại bỏ phụ đề…", start_percent=10, end_percent=98, cleanup_path=out)
    entry = ff.file_entry(out, f"{source.stem}_nosubs.{container}")
    task.update(100, "Đã loại bỏ phụ đề")
    return {
        "message": f"Đã xóa {len(indices)} track phụ đề",
        "outputs": [entry],
        "removed_tracks": indices,
        "remaining_tracks": len(tracks) - len(indices),
    }


def remove_hardsub(
    task: Task,
    input_path: str,
    regions,
    start: float = 0.0,
    end: float | None = None,
    normalized: bool = True,
    method: str = "telea",
    dilate: int = 7,
    radius: int = 3,
    temporal: bool = True,
    temporal_strength: float = 0.45,
) -> dict:
    return inpaint_engine.process_video(
        task,
        input_path,
        regions=regions,
        start=start,
        end=end,
        normalized=normalized,
        method=method,
        dilate=dilate,
        radius=radius,
        temporal=temporal,
        temporal_strength=temporal_strength,
        crf=18,
        preset="medium",
        suffix="_nosub",
        progress_message="Đang xóa phụ đề gắn cứng…",
    )
