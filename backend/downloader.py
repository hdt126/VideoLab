"""Video downloader: MP4 video or MP3 audio only (public / permitted sources).

All technical format selection stays inside yt-dlp. The public API accepts only
``output_type='mp4'`` or ``output_type='mp3'`` and an optional quality tier.
Every successful result is verified with FFprobe before being reported as done.
"""
from __future__ import annotations

import ipaddress
import shutil
import socket
from pathlib import Path
from urllib.parse import urlparse

import config
from backend import ffmpeg_manager, ffmpeg_utils as ff
from backend.task_manager import Task, TaskCancelled

try:
    import yt_dlp
except ImportError:  # pragma: no cover
    yt_dlp = None


OUTPUT_TYPES = {"mp4", "mp3"}
QUALITY_CHOICES = {"best", "2160", "1440", "1080", "720", "480", "360"}
QUALITY_LABELS = {
    "best": "Tốt nhất có sẵn",
    "2160": "2160p (4K)",
    "1440": "1440p (2K)",
    "1080": "1080p (Full HD)",
    "720": "720p (HD)",
    "480": "480p (SD)",
    "360": "360p",
}
_MP3_BITRATE = "192k"


class DownloadCancelled(Exception):
    pass


def _require_ytdlp():
    if yt_dlp is None:
        raise RuntimeError("Chưa cài yt-dlp. Chạy: .venv\\Scripts\\pip install yt-dlp")
    return yt_dlp


def validate_output_type(value: str) -> str:
    output_type = str(value or "").strip().lower()
    if output_type not in OUTPUT_TYPES:
        raise ValueError("Định dạng đầu ra không hợp lệ. Chỉ hỗ trợ MP4 hoặc MP3.")
    return output_type


def validate_quality_value(value: str) -> str:
    quality = str(value or "best").strip().lower()
    if quality == "best":
        return quality
    if quality.isdigit() and 1 <= int(quality) <= 4320:
        return quality
    if quality in QUALITY_CHOICES:
        return quality
    raise ValueError("Mức chất lượng không hợp lệ.")


def _ensure_public_url(parsed) -> None:
    """Block localhost/private-network targets unless explicitly allowed."""
    if config.allow_local_urls():
        return
    host = parsed.hostname or ""
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise ValueError("Không phân giải được tên miền của URL") from exc
    for info in infos:
        address = info[4][0]
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            continue
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise ValueError("URL trỏ tới địa chỉ nội bộ không được phép. Chỉ tải từ nguồn công khai.")


def validate_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        raise ValueError("Hãy nhập URL video")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("URL không hợp lệ (chỉ hỗ trợ http/https)")
    _ensure_public_url(parsed)
    return url


def _base_opts() -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "socket_timeout": 30,
        "retries": 3,
        "extractor_retries": 2,
        "noplaylist": True,
        "ffmpeg_location": ffmpeg_manager.ffmpeg_dir(),
        "windowsfilenames": True,
        "ignoreerrors": False,
        "no_color": True,
    }
    cookies = config.BASE_DIR / "cookies.txt"
    if cookies.is_file():
        opts["cookiefile"] = str(cookies)
    return opts


def _friendly_error(message: str) -> str:
    low = (message or "").lower()
    if "sign in to confirm" in low or ("bot" in low and "confirm" in low):
        return (
            "Nguồn yêu cầu xác minh đăng nhập (chống bot). Hãy thử lại sau, dùng URL khác, "
            "hoặc đặt cookies.txt (định dạng Netscape) vào thư mục VideoLab."
        )
    if "private video" in low:
        return "Video ở chế độ riêng tư, không thể tải."
    if "video unavailable" in low or "removed" in low:
        return "Video không còn khả dụng hoặc đã bị gỡ."
    if "unsupported url" in low:
        return "URL này không được yt-dlp hỗ trợ."
    if "http error 403" in low:
        return "Nguồn từ chối truy cập (HTTP 403). Thử cập nhật yt-dlp hoặc dùng cookies.txt."
    if "drm" in low:
        return "Nội dung được bảo vệ DRM. VideoLab không vượt qua DRM."
    if "requested format" in low:
        return "Định dạng đã chọn không còn khả dụng. Hãy phân tích lại nguồn."
    if "timed out" in low or "timeout" in low:
        return "Kết nối tới nguồn bị quá thời gian. Kiểm tra mạng và thử lại."
    return message


def _extract_info(url: str) -> dict:
    ytdlp = _require_ytdlp()
    opts = _base_opts()
    opts["skip_download"] = True
    try:
        with ytdlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(_friendly_error(str(exc))) from exc
    if not info:
        raise RuntimeError("Không lấy được thông tin nguồn")
    if info.get("_has_drm"):
        raise RuntimeError("Nội dung được bảo vệ DRM. VideoLab không vượt qua DRM.")
    if info.get("is_live"):
        raise RuntimeError("Không hỗ trợ tải livestream đang phát.")
    return info


def _format_rows(info: dict) -> list[dict]:
    """Internal technical view used to compute available quality tiers."""
    rows: list[dict] = []
    seen: set[tuple] = set()
    for fmt in info.get("formats") or []:
        if not fmt.get("format_id"):
            continue
        ext = (fmt.get("ext") or "").lower()
        vcodec = fmt.get("vcodec") or "unknown"
        height = int(fmt.get("height") or 0)
        key = (height, ext, vcodec, fmt.get("acodec"))
        if key in seen:
            continue
        seen.add(key)
        rows.append({
            "format_id": str(fmt["format_id"]),
            "height": height,
            "ext": ext,
            "vcodec": vcodec,
            "acodec": fmt.get("acodec") or "unknown",
            "has_video": vcodec != "none" and not (vcodec == "unknown" and ext in {"m4a", "mp3", "opus", "ogg", "aac", "wav"}),
            "has_audio": (fmt.get("acodec") or "none") != "none",
            "filesize": int(fmt.get("filesize") or fmt.get("filesize_approx") or 0),
        })
    return rows


def _source_heights(info: dict, url: str) -> list[int]:
    """Heights from yt-dlp, with FFprobe fallback for direct media URLs."""
    heights = sorted(
        {int(f.get("height") or 0) for f in (info.get("formats") or []) if f.get("height")},
        reverse=True,
    )
    if heights:
        return heights
    height = int(info.get("height") or 0)
    if not height:
        try:
            data = ff.probe_json(url)
            height = next(
                (int(s.get("height") or 0) for s in data.get("streams", []) if s.get("codec_type") == "video" and s.get("height")),
                0,
            )
        except Exception:  # noqa: BLE001 - quality tiers are optional
            height = 0
    return [height] if height else []


def analyze(url: str) -> dict:
    """Analyze without downloading. Technical details stay internal."""
    url = validate_url(url)
    info = _extract_info(url)
    rows = _format_rows(info)
    heights = _source_heights(info, url)
    duration = float(info.get("duration") or 0)
    return {
        "url": info.get("webpage_url") or url,
        "title": info.get("title") or "Video",
        "uploader": info.get("uploader") or info.get("channel") or "",
        "duration": round(duration, 2),
        "duration_human": ff.format_time(duration),
        "thumbnail": info.get("thumbnail") or "",
        "description": (info.get("description") or "")[:500],
        "extractor": info.get("extractor_key") or info.get("extractor") or "",
        "view_count": info.get("view_count"),
        "upload_date": info.get("upload_date") or "",
        "available_heights": heights,
        "quality_labels": QUALITY_LABELS,
        "output_types": sorted(OUTPUT_TYPES),
    }


def _validate_quality_available(quality: str, heights: list[int]) -> None:
    if quality == "best":
        return
    if not heights:
        raise ValueError(
            "Nguồn không cung cấp thông tin độ phân giải để chọn mức cụ thể. "
            "Hãy dùng 'Tốt nhất có sẵn'."
        )
    wanted = int(quality)
    if wanted in heights:
        return
    nearest = min(heights, key=lambda h: (abs(h - wanted), h < wanted, h))
    raise ValueError(
        f"Mức {QUALITY_LABELS.get(quality, f'{quality}p')} không có sẵn từ nguồn này. "
        f"Mức gần nhất: {nearest}p. Hãy chọn mức đó hoặc 'Tốt nhất có sẵn'."
    )


def _mp4_selector(quality: str) -> str:
    if quality != "best":
        height = int(quality)
        return (
            f"bestvideo[height<={height}][ext=mp4][vcodec^=avc1]+bestaudio[ext=m4a]/"
            f"bestvideo[height<={height}]+bestaudio/best[height<={height}]/best"
        )
    return (
        "bestvideo[ext=mp4][vcodec^=avc1]+bestaudio[ext=m4a]/"
        "bestvideo+bestaudio/best"
    )


def _mp3_selector() -> str:
    return "bestaudio/best"


def _progress_hook(task: Task):
    def hook(data: dict) -> None:
        if task.cancelled:
            raise DownloadCancelled()
        status = data.get("status")
        if status == "downloading":
            total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
            downloaded = data.get("downloaded_bytes") or 0
            speed = data.get("speed") or 0
            eta = data.get("eta")
            pct = 3 + 88 * min(1.0, downloaded / total) if total else max(3.0, min(90.0, task.progress + 0.5))
            speed_txt = f"{ff.human_size(speed)}/s" if speed else "—"
            eta_txt = f"{int(eta)}s" if isinstance(eta, (int, float)) else "—"
            detail = f"{downloaded * 100 / total:.1f}% · {speed_txt} · còn {eta_txt}" if total else speed_txt
            task.update(pct, f"Đang tải: {detail}")
        elif status == "finished":
            task.update(91, "Đã tải xong, đang kiểm tra luồng…")

    return hook


def _collect_files(folder: Path) -> list[Path]:
    ignore = {".part", ".ytdl", ".temp", ".json", ".jpg", ".jpeg", ".png", ".webp"}
    files = [
        p for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() not in ignore and p.stat().st_size > 0
    ]
    files.sort(key=lambda p: p.stat().st_size, reverse=True)
    return files


def _stream_info(path: Path) -> dict:
    return ff.probe_json(path)


def _has_video(data: dict) -> bool:
    return any(s.get("codec_type") == "video" for s in data.get("streams", []))


def _has_audio(data: dict) -> bool:
    return any(s.get("codec_type") == "audio" for s in data.get("streams", []))


def _verify_readable(path: Path) -> None:
    proc = ff.run_command(
        [ff.ffmpeg(), "-hide_banner", "-loglevel", "error", "-i", str(path), "-f", "null", "-"],
        timeout=180,
    )
    if proc.returncode != 0:
        raise RuntimeError("FFmpeg không đọc được file đầu ra.")


def _verify_mp4(path: Path, expect_audio: bool) -> None:
    if path.suffix.lower() != ".mp4":
        raise RuntimeError("Đầu ra không phải .mp4")
    data = _stream_info(path)
    fmt = (data.get("format") or {}).get("format_name") or ""
    if "mp4" not in fmt:
        raise RuntimeError(f"FFprobe không nhận diện container MP4 ({fmt}).")
    if not _has_video(data):
        raise RuntimeError("File MP4 không chứa luồng video.")
    if expect_audio and not _has_audio(data):
        raise RuntimeError("Nguồn có âm thanh nhưng file MP4 thiếu luồng audio.")
    _verify_readable(path)


def _verify_mp3(path: Path) -> None:
    if path.suffix.lower() != ".mp3":
        raise RuntimeError("Đầu ra không phải .mp3")
    data = _stream_info(path)
    streams = data.get("streams") or []
    if _has_video(data):
        raise RuntimeError("File MP3 không được chứa luồng video.")
    audios = [s for s in streams if s.get("codec_type") == "audio"]
    if len(audios) != 1 or (audios[0].get("codec_name") or "").lower() != "mp3":
        raise RuntimeError("FFprobe xác nhận đầu ra không phải audio MP3 hợp lệ.")
    _verify_readable(path)


def _final_output(task: Task, title: str, extension: str) -> Path:
    stem = ff.safe_filename(title or task.label)[:70] or task.kind
    return ff.output_file(task, stem, extension)


def download(
    task: Task,
    url: str,
    output_type: str = "mp4",
    quality: str = "best",
) -> dict:
    """Download one public source to a verified MP4 or MP3 file."""
    url = validate_url(url)
    output_type = validate_output_type(output_type)
    quality = validate_quality_value(quality)

    ffmpeg_manager.require_ffmpeg()
    ffmpeg_manager.require_ffprobe()

    info = _extract_info(url)
    heights = _source_heights(info, url)
    _validate_quality_available(quality, heights)

    tmpdir = config.TEMP_DIR / f"dl_{task.id}"
    tmpdir.mkdir(parents=True, exist_ok=True)
    target: Path | None = None
    try:
        opts = _base_opts()
        opts.update({
            "outtmpl": str(tmpdir / "%(title).80s.%(ext)s"),
            "format": _mp4_selector(quality) if output_type == "mp4" else _mp3_selector(),
            "progress_hooks": [_progress_hook(task)],
            "concurrent_fragment_downloads": 4,
            "writethumbnail": False,
            "overwrites": True,
            "restrictfilenames": False,
        })
        task.update(2, "Đang kết nối tới nguồn…")
        ytdlp = _require_ytdlp()
        try:
            with ytdlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True) or info
        except DownloadCancelled:
            raise TaskCancelled()
        except Exception as exc:  # noqa: BLE001
            if task.cancelled:
                raise TaskCancelled()
            raise RuntimeError(_friendly_error(str(exc))) from exc

        if task.cancelled:
            raise TaskCancelled()
        files = _collect_files(tmpdir)
        if not files:
            raise RuntimeError("Tải xong nhưng không tìm thấy tệp dữ liệu. Kiểm tra nguồn và dung lượng ổ đĩa.")
        source = files[0]
        source_data = _stream_info(source)
        title = (info or {}).get("title") or task.label

        if output_type == "mp4":
            expect_audio = _has_audio(source_data)
            src_fmt = ((source_data.get("format") or {}).get("format_name") or "").lower()
            video_codecs = [s.get("codec_name") for s in source_data.get("streams", []) if s.get("codec_type") == "video"]
            audio_codecs = [s.get("codec_name") for s in source_data.get("streams", []) if s.get("codec_type") == "audio"]
            compatible = (
                "mp4" in src_fmt
                and video_codecs
                and all(c in ("h264", "avc1") for c in video_codecs)
                and all(c in ("aac", "mp4a") for c in audio_codecs)
            )
            target = _final_output(task, title, ".mp4")
            if compatible:
                task.update(92, "Đang ghép MP4 (giữ nguyên codec)…")
                args = [
                    "-i", str(source), "-map", "0:v:0", "-map", "0:a:0?",
                    "-c", "copy", "-avoid_negative_ts", "make_zero",
                    "-movflags", "+faststart", str(target),
                ]
                ff.run_ffmpeg(
                    task, args, duration=ff.video_duration(source),
                    progress_message="Đang ghép MP4…", start_percent=92, end_percent=98,
                    cleanup_path=target,
                )
                reencoded = False
            else:
                ffmpeg_manager.require_encoder("libx264")
                if expect_audio:
                    ffmpeg_manager.require_encoder("aac")
                task.update(92, "Đang chuyển mã sang H.264/AAC để xuất MP4…")
                args = [
                    "-i", str(source), "-map", "0:v:0", "-map", "0:a:0?",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                    "-pix_fmt", "yuv420p",
                ]
                if expect_audio:
                    args += ["-c:a", "aac", "-b:a", "192k"]
                args += ["-movflags", "+faststart", str(target)]
                ff.run_ffmpeg(
                    task, args, duration=ff.video_duration(source),
                    progress_message="Đang chuyển mã MP4…", start_percent=92, end_percent=98,
                    cleanup_path=target,
                )
                reencoded = True
            task.update(99, "Đang kiểm tra file MP4…")
            _verify_mp4(target, expect_audio)
            message = "Tải MP4 hoàn tất"
            if reencoded:
                message += " (đã chuyển mã sang H.264/AAC để tương thích MP4)"
        else:
            if not _has_audio(source_data):
                raise RuntimeError("Nguồn không có luồng âm thanh để tải MP3.")
            target = _final_output(task, title, ".mp3")
            if source.suffix.lower() == ".mp3":
                task.update(92, "Đang hoàn tất MP3…")
                shutil.copy2(source, target)
            else:
                ffmpeg_manager.require_encoder("libmp3lame")
                task.update(92, "Đang chuyển đổi sang MP3…")
                args = [
                    "-i", str(source), "-vn", "-map", "0:a:0",
                    "-c:a", "libmp3lame", "-b:a", _MP3_BITRATE,
                    "-map_metadata", "0", str(target),
                ]
                ff.run_ffmpeg(
                    task, args, duration=ff.video_duration(source),
                    progress_message="Đang chuyển MP3…", start_percent=92, end_percent=98,
                    cleanup_path=target,
                )
            task.update(99, "Đang kiểm tra file MP3…")
            _verify_mp3(target)
            message = "Tải MP3 hoàn tất"

        entry = ff.file_entry(target, f"{ff.safe_filename(title)[:70]}.{output_type}")
        task.update(100, message)
        return {
            "message": message,
            "outputs": [entry],
            "title": title,
            "output_type": output_type,
            "quality": quality if output_type == "mp4" else None,
        }
    except TaskCancelled:
        if target and target.exists():
            target.unlink(missing_ok=True)
        raise
    except Exception:
        if target and target.exists():
            target.unlink(missing_ok=True)
        raise
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def cleanup_partial(prefix: str) -> None:
    """Legacy helper kept for callers; temporary files now live under temp/."""
    for folder in (config.TEMP_DIR, config.OUTPUT_DIR):
        for path in folder.glob(f"{prefix}*"):
            try:
                if path.is_file():
                    path.unlink(missing_ok=True)
            except OSError:
                pass
