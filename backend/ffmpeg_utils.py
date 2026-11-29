"""FFmpeg / FFprobe helpers: probing, progress parsing, safe execution."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import Iterable

import config
from backend import ffmpeg_manager
from backend.task_manager import Task, TaskCancelled


class FFmpegError(RuntimeError):
    pass


def ffmpeg() -> str:
    try:
        return ffmpeg_manager.require_ffmpeg()
    except ffmpeg_manager.FFmpegNotAvailable as exc:
        raise FFmpegError(str(exc)) from exc


def ffprobe() -> str:
    try:
        return ffmpeg_manager.require_ffprobe()
    except ffmpeg_manager.FFmpegNotAvailable as exc:
        raise FFmpegError(str(exc)) from exc


def _prepare_args(args: Iterable[str]) -> list[str]:
    """Apply resource limits and validate output location before running."""
    values = [str(a) for a in args]
    limits = config.resource_limits()
    threads = limits["cpu_threads"]
    if threads and values:
        # -threads is an output option; insert just before the final output path.
        values = values[:-1] + ["-threads", str(threads)] + values[-1:]
    if values:
        output = Path(values[-1])
        if output.parent.exists() and output.suffix.lower() not in (".srt", ".ass", ".vtt"):
            try:
                usage = shutil.disk_usage(output.parent)
                # Require at least 256 MB headroom for encoding temp data.
                if usage.free < 256 * 1024 * 1024:
                    raise FFmpegError("Ổ đĩa gần đầy (dưới 256 MB trống). Hãy giải phóng dung lượng trước khi xử lý.")
            except OSError:
                pass
    return values


def _no_window() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def probe_json(path: str | Path) -> dict:
    cmd = [
        ffprobe(), "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", "-show_chapters", str(path),
    ]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
        creationflags=_no_window(), timeout=120,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or "").strip().splitlines()
        raise FFmpegError("Không đọc được media: " + (detail[-1] if detail else "FFprobe thất bại"))
    try:
        return json.loads(proc.stdout or "{}")
    except ValueError as exc:
        raise FFmpegError("FFprobe trả về dữ liệu không hợp lệ") from exc


def _fraction(value: str | None) -> float | None:
    if not value:
        return None
    try:
        if "/" in value:
            num, den = value.split("/", 1)
            den_f = float(den)
            return float(num) / den_f if den_f else None
        return float(value)
    except (ValueError, ZeroDivisionError):
        return None


def video_duration(path: str | Path) -> float:
    data = probe_json(path)
    try:
        return float(data.get("format", {}).get("duration") or 0)
    except (TypeError, ValueError):
        for stream in data.get("streams", []):
            if stream.get("codec_type") == "video" and stream.get("duration"):
                try:
                    return float(stream["duration"])
                except (TypeError, ValueError):
                    pass
    return 0.0


def run_ffmpeg(
    task: Task,
    args: Iterable[str],
    duration: float | None = None,
    progress_message: str = "Đang xử lý",
    start_percent: float = 0.0,
    end_percent: float = 100.0,
    cwd: str | Path | None = None,
    cleanup_path: str | Path | None = None,
) -> str:
    """Run FFmpeg, stream progress into ``task`` and support cancellation.

    Returns the tail of stderr (useful for warnings).
    """
    prepared = _prepare_args(args)
    cmd = [
        ffmpeg(), "-hide_banner", "-nostdin", "-y",
        "-progress", "pipe:1", "-nostats", *prepared,
    ]
    task.check_cancelled()
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        cwd=str(cwd) if cwd else None,
        creationflags=_no_window(),
    )
    task.register_process(proc)
    tail: deque[str] = deque(maxlen=60)
    stderr_lines: list[str] = []

    def read_stderr() -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            line = line.rstrip()
            if not line:
                continue
            tail.append(line)
            stderr_lines.append(line)
            del stderr_lines[:-80]

    stderr_thread = threading.Thread(target=read_stderr, daemon=True)
    stderr_thread.start()

    span = max(0.0, end_percent - start_percent)
    last_update = 0.0
    try:
        assert proc.stdout is not None
        for raw in proc.stdout:
            line = raw.strip()
            if task.cancelled:
                task.kill_processes()
                break
            if not line or "=" not in line:
                continue
            key, value = line.split("=", 1)
            if key in ("out_time_us", "out_time_ms") and duration and duration > 0:
                # FFmpeg reports microseconds in both fields.
                try:
                    seconds = float(value) / 1_000_000.0
                except ValueError:
                    continue
                ratio = max(0.0, min(1.0, seconds / duration))
                now = time.time()
                if now - last_update > 0.25 or ratio >= 1:
                    task.update(start_percent + span * ratio, progress_message)
                    last_update = now
            elif key == "progress" and value == "end":
                task.update(end_percent, progress_message)
        proc.wait(timeout=30)
    finally:
        if proc.poll() is None:
            task.kill_processes()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
        stderr_thread.join(timeout=2)
        for stream in (proc.stdout, proc.stderr):
            try:
                if stream:
                    stream.close()
            except Exception:
                pass
        task.unregister_process(proc)
        if cleanup_path and (task.cancelled or proc.returncode not in (0, None)):
            try:
                Path(cleanup_path).unlink(missing_ok=True)
            except OSError:
                pass

    if task.cancelled:
        raise TaskCancelled()

    if proc.returncode != 0:
        detail = "\n".join(list(tail)[-8:]) or "FFmpeg thất bại"
        raise FFmpegError(_friendly_ffmpeg_error(detail))
    return "\n".join(list(tail)[-8:])


def _friendly_ffmpeg_error(detail: str) -> str:
    low = detail.lower()
    if "no such file or directory" in low:
        return "Không tìm thấy tệp đầu vào.\n" + detail
    if "invalid data found" in low:
        return "Tệp không phải video hợp lệ hoặc đã bị hỏng.\n" + detail
    if "unknown encoder" in low:
        return "Bản FFmpeg này không hỗ trợ codec được chọn.\n" + detail
    if "permission denied" in low:
        return "Không có quyền ghi tệp đầu ra (tệp đang được mở bởi ứng dụng khác?).\n" + detail
    if "does not contain any stream" in low:
        return "Tệp không chứa luồng media phù hợp.\n" + detail
    if "moov atom not found" in low:
        return "Video MP4 bị thiếu moov atom (tệp chưa tải xong hoặc bị hỏng).\n" + detail
    return "FFmpeg xử lý thất bại:\n" + detail


def run_command(cmd: list[str], timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
        creationflags=_no_window(), timeout=timeout,
    )


def parse_time(value, default: float = 0.0) -> float:
    """Accept 12.5, '12.5', '00:01:12.5' or '01:12'."""
    if value is None or value == "":
        return default
    if isinstance(value, (int, float)):
        return max(0.0, float(value))
    text = str(value).strip().replace(",", ".")
    if re.fullmatch(r"\d+(\.\d+)?", text):
        return max(0.0, float(text))
    parts = text.split(":")
    try:
        parts = [float(p) for p in parts]
    except ValueError as exc:
        raise ValueError(f"Thời gian không hợp lệ: {value}") from exc
    if len(parts) == 2:
        return max(0.0, parts[0] * 60 + parts[1])
    if len(parts) == 3:
        return max(0.0, parts[0] * 3600 + parts[1] * 60 + parts[2])
    raise ValueError(f"Thời gian không hợp lệ: {value}")


def format_time(seconds: float | None) -> str:
    if seconds is None:
        return "--:--"
    seconds = max(0, float(seconds))
    hours, rem = divmod(int(seconds), 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def human_size(num: float | int | None) -> str:
    if num is None:
        return "—"
    num = float(num)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num < 1024 or unit == "TB":
            return f"{num:.1f} {unit}" if unit != "B" else f"{int(num)} B"
        num /= 1024
    return f"{num:.1f} TB"


def even(value: int) -> int:
    value = int(value)
    return value if value % 2 == 0 else value - 1


def unique_output(name: str, suffix: str | None = None, directory: Path | None = None) -> Path:
    directory = directory or config.OUTPUT_DIR
    directory.mkdir(parents=True, exist_ok=True)
    stem = safe_filename(Path(name).stem)[:80] or "videolab"
    ext = suffix if suffix is not None else Path(name).suffix
    if ext and not ext.startswith("."):
        ext = "." + ext
    candidate = directory / f"{stem}{ext}"
    counter = 2
    while candidate.exists():
        candidate = directory / f"{stem} ({counter}){ext}"
        counter += 1
    return candidate


def safe_filename(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name or "")
    name = re.sub(r"\s+", " ", name).strip(" .")
    return name or "file"


def output_file(task: Task, stem: str, ext: str) -> Path:
    ext = ext if ext.startswith(".") else "." + ext
    safe = safe_filename(stem)[:70] or task.kind
    return config.OUTPUT_DIR / f"{safe}_{task.id[:6]}{ext}"


def file_entry(path: Path, label: str | None = None) -> dict:
    path = Path(path)
    return {
        "name": path.name,
        "label": label or path.name,
        "size": path.stat().st_size if path.exists() else 0,
        "size_human": human_size(path.stat().st_size if path.exists() else 0),
        "url": f"/api/files/output/{path.name}",
        "download_url": f"/api/files/output/{path.name}?download=1",
    }
