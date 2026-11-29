"""Extract subtitle tracks to SRT / ASS / VTT."""
from __future__ import annotations

import zipfile
from pathlib import Path

import config
from backend import ffmpeg_utils as ff
from backend import video_info
from backend.task_manager import Task

CODEC_BY_FORMAT = {"srt": "srt", "ass": "ass", "vtt": "webvtt"}


def list_tracks(input_path: str) -> list[dict]:
    return video_info.subtitle_streams(input_path)


def extract(task: Task, input_path: str, relative_indices: list[int], fmt: str = "srt") -> dict:
    source = Path(input_path)
    if not source.exists():
        raise FileNotFoundError("Tệp đầu vào không tồn tại")
    fmt = (fmt or "srt").lower().lstrip(".")
    if fmt not in CODEC_BY_FORMAT:
        raise ValueError("Định dạng phụ đề không hợp lệ (SRT, ASS, VTT)")

    tracks = video_info.subtitle_streams(source)
    if not tracks:
        raise ValueError("Video không chứa track phụ đề nào")
    by_index = {t["relative_index"]: t for t in tracks}
    indices = sorted({int(i) for i in relative_indices if int(i) in by_index})
    if not indices:
        raise ValueError("Hãy chọn ít nhất một track phụ đề")
    for index in indices:
        if by_index[index]["bitmap"]:
            raise ValueError(
                f"Track #{index + 1} là phụ đề dạng hình ảnh ({by_index[index]['codec']}), "
                "không thể chuyển sang SRT/ASS/VTT. Hãy dùng chức năng Subtitle Remover."
            )

    duration = ff.video_duration(source)
    work_dir = config.TEMP_DIR / f"subs_{task.id}"
    work_dir.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []
    try:
        for order, index in enumerate(indices):
            track = by_index[index]
            lang = ff.safe_filename(track["language"] or "und")[:20]
            title = ff.safe_filename(track["title"])[:40] if track["title"] else ""
            base = f"{source.stem}.track{index + 1}.{lang}"
            if title:
                base += f".{title}"
            target = work_dir / f"{base}.{fmt}"
            task.update(
                5 + 90 * order / max(1, len(indices)),
                f"Đang trích xuất track #{index + 1} ({track['codec']})…",
            )
            args = [
                "-i", str(source), "-map", f"0:s:{index}", "-c:s", CODEC_BY_FORMAT[fmt],
                "-map_metadata", "-1", str(target),
            ]
            ff.run_ffmpeg(
                task, args, duration=duration,
                progress_message=f"Đang trích xuất track #{index + 1}…",
                start_percent=5 + 90 * order / max(1, len(indices)),
                end_percent=5 + 90 * (order + 1) / max(1, len(indices)),
                cleanup_path=target,
            )
            if not target.exists() or target.stat().st_size == 0:
                raise RuntimeError(f"Track #{index + 1} không tạo được tệp phụ đề")
            created.append(target)

        if len(created) == 1:
            final = ff.output_file(task, created[0].stem, f".{fmt}")
            created[0].replace(final)
            outputs = [ff.file_entry(final)]
        else:
            zip_path = ff.output_file(task, f"{source.stem}_subtitles", ".zip")
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for file in created:
                    zf.write(file, arcname=file.name)
            outputs = [ff.file_entry(zip_path, f"{source.stem}_subtitles.zip")]
        task.update(100, "Trích xuất phụ đề hoàn tất")
        return {
            "message": f"Đã trích xuất {len(created)} track phụ đề",
            "outputs": outputs,
            "tracks": [by_index[i] for i in indices],
            "format": fmt,
        }
    finally:
        for file in created:
            try:
                file.unlink(missing_ok=True)
            except OSError:
                pass
        try:
            work_dir.rmdir()
        except OSError:
            pass
