"""VideoLab – Flask application and JSON API."""
from __future__ import annotations

import atexit
import json
from datetime import timedelta
import logging
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import traceback
import uuid
import webbrowser
from pathlib import Path
from urllib.parse import urlparse

from flask import Flask, jsonify, redirect, render_template, request, send_from_directory, session, url_for
from werkzeug.exceptions import HTTPException

import config
from backend import auth, compressor, converter, cutter, downloader, ffmpeg_manager, subtitle_extractor, subtitle_remover, text_remover, video_info
from backend import ffmpeg_utils as ff
from backend.storage import storage
from backend.task_manager import Task, TaskQueueFull, manager

try:
    import cv2
except Exception:  # pragma: no cover
    cv2 = None
try:
    import yt_dlp
except Exception:  # pragma: no cover
    yt_dlp = None

app = Flask(__name__, static_folder=str(config.STATIC_DIR), template_folder=str(config.TEMPLATE_DIR))
app.secret_key = os.environ.get("VIDEOLAB_SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = config.max_upload_bytes()
# Set by serve(): the hard request-body cap baked into the waitress server.
# Unlike Flask's limit it cannot change at runtime, so settings changes above
# it need a restart to take effect.
WAITRESS_BODY_CAP = None


def effective_upload_bytes() -> int:
    """The upload size the browser can really use right now.

    Settings can be raised at runtime, but the waitress server cap is fixed at
    startup and cuts the connection before Flask can answer. Report (and
    enforce) the smaller of the two so the client never sends a doomed body.
    """
    limit = config.max_upload_bytes()
    if WAITRESS_BODY_CAP:
        limit = min(limit, WAITRESS_BODY_CAP)
    return limit


app.config["JSON_SORT_KEYS"] = False
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=12)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_NAME"] = "videolab_session"
# Local desktop mode runs over plain HTTP; web deployments require HTTPS cookies.
app.config["SESSION_COOKIE_SECURE"] = (
    os.environ.get("VIDEOLAB_COOKIE_SECURE", "0" if os.environ.get("VIDEOLAB_AUTH") == "0" else "1") == "1"
)


def setup_logging() -> None:
    """Controlled file logging without leaking secrets to the client."""
    from logging.handlers import RotatingFileHandler

    log_file = config.LOG_DIR / "videolab.log"
    handler = RotatingFileHandler(str(log_file), maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    if not any(isinstance(h, RotatingFileHandler) and getattr(h, "baseFilename", "") == str(log_file) for h in app.logger.handlers):
        app.logger.addHandler(handler)
    app.logger.setLevel(logging.INFO)
    app.logger.propagate = False


setup_logging()


@app.context_processor
def inject_common():
    return {
        "auth_enabled": auth.enabled(),
        "current_user": auth.current_user(),
        "csrf_token_value": auth.csrf_token() if auth.enabled() else "",
        "cloud_mode": config.is_cloud(),
        "max_upload_bytes": effective_upload_bytes(),
        "max_upload_human": ff.human_size(effective_upload_bytes()),
    }


@app.before_request
def security_gate():
    path = request.path
    if path == "/health" or path.startswith("/static/"):
        return None

    if auth.enabled():
        if not auth.current_user() and path != "/login":
            if path.startswith("/api/"):
                return jsonify({"error": "Chưa đăng nhập"}), 401
            return redirect(url_for("login"))
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            token = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token")
            if not auth.validate_csrf(token):
                if path.startswith("/api/"):
                    return jsonify({"error": "CSRF token không hợp lệ"}), 403
                return "CSRF token không hợp lệ", 403

    if request.method == "POST":
        limit = 5 if path == "/login" else 300
        if not auth.rate_limit(f"{request.remote_addr}:{path}", limit):
            if path.startswith("/api/"):
                return jsonify({"error": "Quá nhiều yêu cầu. Thử lại sau."}), 429
            return "Quá nhiều yêu cầu. Thử lại sau.", 429
    return None


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def _json_body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError("Dữ liệu gửi lên không hợp lệ (cần JSON object)")
    return data


def _as_bool(value, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _as_int(value, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


TOKEN_RE = re.compile(r"^[0-9a-f]{12}\.[A-Za-z0-9]{1,8}$", re.IGNORECASE)


def upload_path(token: str) -> Path:
    if not isinstance(token, str) or not TOKEN_RE.fullmatch(token):
        raise ApiError("Mã tệp không hợp lệ. Hãy tải video lên lại.", 400)
    path = config.UPLOAD_DIR / token
    if not path.is_file():
        raise ApiError("Không tìm thấy tệp đã tải lên (có thể đã bị xóa).", 404)
    return path


def upload_name(token: str) -> str:
    meta_file = config.UPLOAD_DIR / f"{token}.json"
    try:
        if meta_file.is_file():
            data = json.loads(meta_file.read_text(encoding="utf-8"))
            name = str(data.get("name") or "").strip()
            if name:
                return name
    except (OSError, ValueError):
        pass
    return token


def _media(token: str) -> tuple[Path, str]:
    return upload_path(token), upload_name(token)


def _upload_entry(token: str, info: dict, name: str) -> dict:
    return {
        "token": token,
        "name": name,
        "size": info.get("size", 0),
        "size_human": info.get("size_human", "—"),
        "url": f"/api/files/upload/{token}",
        "duration": info.get("duration", 0),
        "duration_human": info.get("duration_human", "--:--"),
        "info": info,
    }


def _start(kind: str, label: str, worker, meta: dict | None = None, status: int = 202):
    if storage.is_low():
        raise ApiError("Ổ đĩa gần đầy. Hãy giải phóng dung lượng trước khi tạo tác vụ mới.", 507)
    task = manager.submit(kind, label, worker, meta)
    return jsonify({"task": task.to_dict()}), status


def _output_name(name: str) -> Path:
    if not isinstance(name, str) or not name or Path(name).name != name:
        raise ApiError("Tên tệp không hợp lệ")
    path = config.OUTPUT_DIR / name
    if not path.is_file():
        raise ApiError("Không tìm thấy tệp đầu ra", 404)
    return path


# --------------------------------------------------------------------------- #
# Pages
# --------------------------------------------------------------------------- #
PAGES = {
    "dashboard": ("dashboard.html", "Dashboard", "Tổng quan hoạt động"),
    "downloader": ("downloader.html", "Video Downloader", "Tải video từ nguồn được phép"),
    "converter": ("converter.html", "Video Converter", "Chuyển đổi định dạng, độ phân giải, FPS"),
    "compressor": ("compressor.html", "Video Compressor", "Giảm dung lượng, giữ chất lượng"),
    "cutter": ("cutter.html", "Video Cutter", "Cắt chính xác theo thời gian"),
    "subtitle_remover": ("subtitle_remover.html", "Subtitle Remover", "Xóa phụ đề track hoặc phụ đề gắn cứng"),
    "text_remover": ("text_remover.html", "Text Remover", "Xóa chữ bằng OpenCV Inpainting"),
    "subtitle_extractor": ("subtitle_extractor.html", "Subtitle Extractor", "Trích xuất SRT, ASS, VTT"),
    "video_info": ("video_info.html", "Video Information", "Thông số chi tiết của video"),
    "task_history": ("task_history.html", "Task History", "Lịch sử và trạng thái tác vụ"),
    "settings": ("settings.html", "Settings", "Cấu hình VideoLab"),
}


def _page(key: str):
    template, title, subtitle = PAGES[key]
    return render_template(template, active=key, page_title=title, page_subtitle=subtitle)


@app.route("/")
def page_dashboard():
    return _page("dashboard")


@app.route("/downloader")
def page_downloader():
    return _page("downloader")


@app.route("/converter")
def page_converter():
    return _page("converter")


@app.route("/compressor")
def page_compressor():
    return _page("compressor")


@app.route("/cutter")
def page_cutter():
    return _page("cutter")


@app.route("/subtitle-remover")
def page_subtitle_remover():
    return _page("subtitle_remover")


@app.route("/text-remover")
def page_text_remover():
    return _page("text_remover")


@app.route("/subtitle-extractor")
def page_subtitle_extractor():
    return _page("subtitle_extractor")


@app.route("/video-info")
def page_video_info():
    return _page("video_info")


@app.route("/tasks")
def page_tasks():
    return _page("task_history")


@app.route("/settings")
def page_settings():
    return _page("settings")


def _safe_next(target: str | None) -> str:
    """Only allow local relative paths for post-login redirects."""
    text = str(target or "").strip()
    if not text:
        return "/"
    parsed = urlparse(text)
    if parsed.scheme or parsed.netloc or not text.startswith("/") or text.startswith("//") or "\\" in text:
        return "/"
    return text


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        if auth.verify(username, password):
            auth.login_user(username)
            return redirect(_safe_next(request.args.get("next") or request.form.get("next")))
        error = "Tên đăng nhập hoặc mật khẩu không đúng."
    return render_template(
        "login.html", active="login", page_title="Đăng nhập",
        page_subtitle="VideoLab Web", error=error,
    )


@app.post("/logout")
def logout():
    auth.logout_user()
    return redirect(url_for("login"))


# --------------------------------------------------------------------------- #
# Uploads & files
# --------------------------------------------------------------------------- #
@app.post("/api/upload")
def api_upload():
    files = request.files.getlist("files") or request.files.getlist("file")
    if not files:
        raise ApiError("Chưa chọn tệp nào")
    if storage.is_low():
        raise ApiError("Ổ đĩa gần đầy. Hãy giải phóng dung lượng trước khi upload.", 507)
    uploads: list[dict] = []
    errors: list[str] = []
    if len(files) > 20:
        errors.append(f"Chỉ xử lý tối đa 20 tệp mỗi lần; {len(files) - 20} tệp đã bị bỏ qua.")
    for file_storage in files[:20]:
        original = file_storage.filename or "video"
        ext = Path(original).suffix.lower()
        if ext not in config.VIDEO_EXTENSIONS:
            errors.append(f"{original}: định dạng không được hỗ trợ")
            continue
        token = f"{uuid.uuid4().hex[:12]}{ext}"
        target = config.UPLOAD_DIR / token
        try:
            file_storage.save(target)
            info = video_info.analyze(target)
            if not info.get("has_video"):
                raise ValueError("tệp không chứa luồng video")
            name = ff.safe_filename(original)[:160] or f"video{ext}"
            meta = {"name": name, "uploaded_at": time.time(), "size": target.stat().st_size}
            (config.UPLOAD_DIR / f"{token}.json").write_text(
                json.dumps(meta, ensure_ascii=False), encoding="utf-8"
            )
            uploads.append(_upload_entry(token, info, name))
        except Exception as exc:  # noqa: BLE001
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
            message = str(exc).strip() or "không đọc được video"
            # ffprobe names the stored temp file; show the user's file name instead
            # so internal paths never leak to the browser.
            message = message.replace(str(target), original)
            errors.append(f"{original}: {message}")
    if not uploads:
        raise ApiError("Không tải lên được tệp nào. " + " | ".join(errors[:3]))
    return jsonify({"uploads": uploads, "errors": errors})


@app.get("/api/files/upload/<token>")
def api_upload_file(token: str):
    path = upload_path(token)
    return send_from_directory(
        config.UPLOAD_DIR, path.name, conditional=True,
        download_name=upload_name(token),
    )


@app.get("/api/files/output/<path:name>")
def api_output_file(name: str):
    path = _output_name(name)
    as_download = _as_bool(request.args.get("download"))
    return send_from_directory(
        config.OUTPUT_DIR, path.name, conditional=True,
        as_attachment=as_download, download_name=path.name,
    )


@app.post("/api/media/info")
def api_media_info():
    data = _json_body()
    path, name = _media(data.get("token"))
    info = video_info.analyze(path)
    info["name"] = name
    return jsonify({"info": info})


@app.post("/api/media/thumbnail")
def api_media_thumbnail():
    data = _json_body()
    path, _ = _media(data.get("token"))
    return jsonify(video_info.thumbnail(path))


@app.post("/api/media/subtitles")
def api_media_subtitles():
    data = _json_body()
    path, _ = _media(data.get("token"))
    return jsonify({"tracks": video_info.subtitle_streams(path)})


@app.get("/api/outputs")
def api_outputs():
    limit = max(1, min(100, _as_int(request.args.get("limit"), 20)))
    files = [p for p in config.OUTPUT_DIR.iterdir() if p.is_file() and not p.name.startswith(".")]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    items = []
    for path in files[:limit]:
        stat = path.stat()
        items.append({
            "name": path.name,
            "size": stat.st_size,
            "size_human": ff.human_size(stat.st_size),
            "modified": stat.st_mtime,
            "url": f"/api/files/output/{path.name}",
            "download_url": f"/api/files/output/{path.name}?download=1",
            "ext": path.suffix.lower().lstrip("."),
        })
    return jsonify({"outputs": items, "total": len(files)})


@app.post("/api/outputs/delete")
def api_delete_output():
    data = _json_body()
    path = _output_name(data.get("name"))
    try:
        path.unlink()
    except OSError as exc:
        raise ApiError(f"Không xóa được tệp: {exc}") from exc
    return jsonify({"deleted": path.name})


# --------------------------------------------------------------------------- #
# Tasks
# --------------------------------------------------------------------------- #
@app.get("/api/tasks")
def api_tasks():
    kind = request.args.get("kind")
    limit = max(1, min(300, _as_int(request.args.get("limit"), 100)))
    tasks = manager.list(kind=kind, limit=limit)
    if _as_bool(request.args.get("active")):
        tasks = [t for t in tasks if t["status"] in ("queued", "running")]
    return jsonify({"tasks": tasks, "stats": manager.stats()})


@app.get("/api/tasks/<task_id>")
def api_task(task_id: str):
    task = manager.get(task_id)
    if not task:
        raise ApiError("Không tìm thấy tác vụ", 404)
    return jsonify({"task": task.to_dict()})


@app.post("/api/tasks/<task_id>/cancel")
def api_task_cancel(task_id: str):
    task = manager.get(task_id)
    if not task:
        raise ApiError("Không tìm thấy tác vụ", 404)
    if task.status in ("completed", "failed", "cancelled"):
        raise ApiError("Tác vụ đã kết thúc", 409)
    manager.cancel(task_id)
    return jsonify({"task": task.to_dict(), "cancelled": True})


@app.delete("/api/tasks/<task_id>")
def api_task_delete(task_id: str):
    if not manager.remove(task_id):
        raise ApiError("Không thể xóa tác vụ (đang chạy hoặc không tồn tại)", 409)
    return jsonify({"deleted": task_id})


# --------------------------------------------------------------------------- #
# Downloader
# --------------------------------------------------------------------------- #
@app.post("/api/downloader/analyze")
def api_downloader_analyze():
    data = _json_body()
    try:
        info = downloader.analyze(str(data.get("url") or ""))
    except ValueError as exc:
        raise ApiError(str(exc)) from exc
    except downloader.DownloadError as exc:
        # _log_failure already wrote a sanitized structured line.
        raise ApiError(str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        details = downloader.error_details(str(exc))
        downloader.record_last_error("analyze", exc)
        app.logger.warning(
            "Downloader analyze failed [%s] http_status=%s ip_blocked=%s: %s",
            details["category"], details["http_status"], details["ip_blocked"], details["safe_message"],
        )
        raise ApiError(downloader.friendly_error(str(exc))) from exc
    return jsonify(info)


@app.get("/api/downloader/diagnostics")
def api_downloader_diagnostics():
    """Safe runtime diagnostics for YouTube. Never returns cookie contents."""
    force = str(request.args.get("refresh") or "").lower() in ("1", "true", "yes")
    return jsonify({"diagnostics": downloader.runtime_diagnostics(force=force)})


@app.post("/api/downloader/diagnostics/probe")
def api_downloader_diagnostics_probe():
    """Deep YouTube probe: one verbose extraction, sanitized debug lines only."""
    data = _json_body()
    url = str(data.get("url") or "").strip() or None
    try:
        result = downloader.probe_youtube(url)
    except downloader.ProbeBusy as exc:
        raise ApiError(str(exc), 429) from exc
    except ValueError as exc:
        raise ApiError(str(exc)) from exc
    return jsonify({"probe": result})


@app.post("/api/downloader/download")
def api_downloader_download():
    data = _json_body()
    url = str(data.get("url") or "").strip()
    try:
        downloader.validate_url(url)
    except ValueError as exc:
        raise ApiError(str(exc)) from exc
    try:
        output_type = downloader.validate_output_type(data.get("output_type"))
        quality = downloader.validate_quality_value(data.get("quality") or "best")
    except ValueError as exc:
        raise ApiError(str(exc)) from exc
    title = str(data.get("title") or url)[:120]
    label = f"Tải {'MP4' if output_type == 'mp4' else 'MP3'} • {title}"

    def work(task: Task):
        return downloader.download(task, url, output_type=output_type, quality=quality)

    return _start("downloader", label, work, {"url": url, "title": title, "output_type": output_type, "quality": quality})


# --------------------------------------------------------------------------- #
# Converter / Compressor / Cutter
# --------------------------------------------------------------------------- #
@app.post("/api/converter/convert")
def api_converter_convert():
    data = _json_body()
    tokens = data.get("tokens") or ([data.get("token")] if data.get("token") else [])
    if not isinstance(tokens, list) or not tokens:
        raise ApiError("Chưa chọn video để chuyển đổi")
    if len(tokens) > 20:
        raise ApiError("Tối đa 20 video mỗi lần chuyển đổi hàng loạt")
    if storage.is_low():
        raise ApiError("Ổ đĩa gần đầy. Hãy giải phóng dung lượng trước khi chuyển đổi.", 507)
    fmt = str(data.get("format") or "mp4").lower().lstrip(".")
    if fmt not in converter.FORMATS:
        raise ApiError("Định dạng đầu ra không hợp lệ")
    profile = str(data.get("profile") or "")
    preset_cfg = converter.PROFILES.get(profile, {})
    settings = config.load_settings()

    def value(key, default):
        raw = data.get(key)
        return raw if raw not in (None, "") else preset_cfg.get(key, default)

    options = {
        "fmt": fmt,
        "resolution": str(value("resolution", "source")),
        "fps": str(value("fps", "source")),
        "video_bitrate": data.get("bitrate") or None,
        "crf": _as_int(value("crf", settings["default_crf"]), settings["default_crf"]),
        "preset": str(value("preset", settings["default_preset"])),
        "audio_mode": str(data.get("audio_mode") or "encode"),
        "audio_bitrate": str(data.get("audio_bitrate") or settings["audio_bitrate"]),
    }
    created = []
    for token in tokens:
        path, name = _media(token)

        def work(task: Task, path=path, name=name):
            return converter.convert(task, str(path), **options)

        task = manager.submit("converter", f"Chuyển đổi • {name}", work, {"token": token, "name": name})
        created.append(task.to_dict())
    return jsonify({"tasks": created}), 202


@app.post("/api/compressor/compress")
def api_compressor_compress():
    data = _json_body()
    tokens = data.get("tokens") or ([data.get("token")] if data.get("token") else [])
    if not isinstance(tokens, list) or not tokens:
        raise ApiError("Chưa chọn video để nén")
    if len(tokens) > 20:
        raise ApiError("Tối đa 20 video mỗi lần nén hàng loạt")
    if storage.is_low():
        raise ApiError("Ổ đĩa gần đầy. Hãy giải phóng dung lượng trước khi nén.", 507)
    quality = str(data.get("quality") or "balanced").lower()
    if quality not in compressor.QUALITY_LEVELS:
        raise ApiError("Mức nén không hợp lệ")
    options = {
        "quality": quality,
        "resolution": str(data.get("resolution") or "source"),
        "audio_bitrate": str(data.get("audio_bitrate") or "128k"),
        "custom_crf": data.get("crf") if data.get("crf") not in (None, "") else None,
        "preset": data.get("preset") or None,
        "vcodec": str(data.get("vcodec") or "libx264"),
        "video_bitrate": data.get("bitrate") or None,
    }
    created = []
    for token in tokens:
        path, name = _media(token)

        def work(task: Task, path=path, name=name):
            return compressor.compress(task, str(path), **options)

        task = manager.submit("compressor", f"Nén video • {name}", work, {"token": token, "name": name})
        created.append(task.to_dict())
    return jsonify({"tasks": created}), 202


@app.post("/api/cutter/cut")
def api_cutter_cut():
    data = _json_body()
    token = data.get("token")
    path, name = _media(token)
    try:
        start = ff.parse_time(data.get("start"), 0)
        end = ff.parse_time(data.get("end"), 0)
    except ValueError as exc:
        raise ApiError(str(exc)) from exc
    if end <= start:
        raise ApiError("Thời điểm kết thúc phải lớn hơn thời điểm bắt đầu")
    mode = str(data.get("mode") or "accurate")
    container = str(data.get("container") or "mp4")

    def work(task: Task):
        return cutter.cut(task, str(path), start, end, mode, container)

    return _start("cutter", f"Cắt video • {name}", work, {"token": token, "name": name})


# --------------------------------------------------------------------------- #
# Subtitle remover
# --------------------------------------------------------------------------- #
@app.post("/api/subtitle-remover/remove-tracks")
def api_subtitle_remove_tracks():
    data = _json_body()
    token = data.get("token")
    path, name = _media(token)
    indices = data.get("indices") or []
    if not isinstance(indices, list):
        raise ApiError("Danh sách track không hợp lệ")
    indices = [_as_int(i, -1) for i in indices]
    if not any(i >= 0 for i in indices):
        raise ApiError("Hãy chọn ít nhất một track phụ đề")
    container = str(data.get("container") or "mkv")

    def work(task: Task):
        return subtitle_remover.remove_tracks(task, str(path), indices, container)

    return _start("subtitle_remover", f"Xóa phụ đề track • {name}", work, {"token": token, "name": name})


@app.post("/api/subtitle-remover/remove-hardsub")
def api_subtitle_remove_hardsub():
    data = _json_body()
    token = data.get("token")
    path, name = _media(token)
    regions = data.get("regions")
    if not isinstance(regions, list) or not regions:
        raise ApiError("Hãy chọn vùng phụ đề cần xóa")
    try:
        start = ff.parse_time(data.get("start"), 0)
        end_raw = data.get("end")
        end = ff.parse_time(end_raw, 0) if end_raw not in (None, "") else None
    except ValueError as exc:
        raise ApiError(str(exc)) from exc

    def work(task: Task):
        return subtitle_remover.remove_hardsub(
            task, str(path), regions, start, end,
            normalized=_as_bool(data.get("normalized"), True),
            method=str(data.get("method") or "telea"),
            dilate=_as_int(data.get("dilate"), 7),
            radius=_as_int(data.get("radius"), 3),
            temporal=_as_bool(data.get("temporal"), True),
            temporal_strength=float(data.get("temporal_strength") or 0.45),
        )

    return _start("subtitle_remover", f"Xóa phụ đề cứng • {name}", work, {"token": token, "name": name})


# --------------------------------------------------------------------------- #
# Text remover
# --------------------------------------------------------------------------- #
@app.post("/api/text-remover/preview")
def api_text_preview():
    data = _json_body()
    path, _ = _media(data.get("token"))
    regions = data.get("regions")
    if not isinstance(regions, list) or not regions:
        raise ApiError("Hãy chọn ít nhất một vùng chữ")
    try:
        result = text_remover.preview(
            str(path),
            ff.parse_time(data.get("time"), 0),
            regions,
            normalized=_as_bool(data.get("normalized"), True),
            method=str(data.get("method") or "telea"),
            dilate=_as_int(data.get("dilate"), 7),
            radius=_as_int(data.get("radius"), 3),
        )
    except ValueError as exc:
        raise ApiError(str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise ApiError(str(exc) or "Không tạo được ảnh xem trước") from exc
    return jsonify(result)


@app.post("/api/text-remover/process")
def api_text_process():
    data = _json_body()
    token = data.get("token")
    path, name = _media(token)
    regions = data.get("regions")
    if not isinstance(regions, list) or not regions:
        raise ApiError("Hãy chọn ít nhất một vùng chữ")
    try:
        start = ff.parse_time(data.get("start"), 0)
        end_raw = data.get("end")
        end = ff.parse_time(end_raw, 0) if end_raw not in (None, "") else None
    except ValueError as exc:
        raise ApiError(str(exc)) from exc

    def work(task: Task):
        return text_remover.remove_text(
            task, str(path), regions, start, end,
            normalized=_as_bool(data.get("normalized"), True),
            method=str(data.get("method") or "telea"),
            dilate=_as_int(data.get("dilate"), 7),
            radius=_as_int(data.get("radius"), 3),
            temporal=_as_bool(data.get("temporal"), True),
            temporal_strength=float(data.get("temporal_strength") or 0.45),
            crf=_as_int(data.get("crf"), 18),
            preset=str(data.get("preset") or config.load_settings()["default_preset"]),
        )

    return _start("text_remover", f"Xóa chữ • {name}", work, {"token": token, "name": name})


# --------------------------------------------------------------------------- #
# Subtitle extractor
# --------------------------------------------------------------------------- #
@app.post("/api/subtitle-extractor/extract")
def api_subtitle_extract():
    data = _json_body()
    token = data.get("token")
    path, name = _media(token)
    indices = data.get("indices") or []
    if not isinstance(indices, list):
        raise ApiError("Danh sách track không hợp lệ")
    indices = [_as_int(i, -1) for i in indices]
    if not any(i >= 0 for i in indices):
        raise ApiError("Hãy chọn ít nhất một track phụ đề")
    fmt = str(data.get("format") or "srt").lower()

    def work(task: Task):
        return subtitle_extractor.extract(task, str(path), indices, fmt)

    return _start("subtitle_extractor", f"Trích xuất phụ đề • {name}", work, {"token": token, "name": name})


# --------------------------------------------------------------------------- #
# Settings / system
# --------------------------------------------------------------------------- #
_tool_cache: dict = {"at": 0.0, "data": {}}


def _dir_size(path: Path) -> int:
    total = 0
    try:
        for root, _dirs, files in os.walk(path):
            for name in files:
                try:
                    total += (Path(root) / name).stat().st_size
                except OSError:
                    continue
    except OSError:
        pass
    return total


def build_status(force: bool = False) -> dict:
    now = time.time()
    if force or now - _tool_cache["at"] > 8:
        tool_status = ffmpeg_manager.startup_status()
        caps = tool_status["capabilities"]
        _tool_cache["data"] = {
            "ffmpeg": {
                "available": tool_status["ffmpeg"]["available"],
                "path": tool_status["ffmpeg"]["path"],
                "version": tool_status["ffmpeg"]["version"],
            },
            "ffprobe": {
                "available": tool_status["ffprobe"]["available"],
                "path": tool_status["ffprobe"]["path"],
                "version": tool_status["ffprobe"]["version"],
            },
            "capabilities": {
                "ok": caps.get("ok", False),
                "missing_encoders": caps.get("missing_encoders", []),
                "missing_decoders": caps.get("missing_decoders", []),
                "missing_filters": caps.get("missing_filters", []),
            },
            "sources": tool_status["sources"],
            "hint": tool_status["hint"],
        }
        _tool_cache["at"] = now
    try:
        usage = shutil.disk_usage(config.BASE_DIR)
        disk = {"total": usage.total, "free": usage.free, "used": usage.used}
    except OSError:
        disk = {"total": 0, "free": 0, "used": 0}
    return {
        **_tool_cache["data"],
        "python": __import__("platform").python_version(),
        "opencv": getattr(cv2, "__version__", None) if cv2 else None,
        "ytdlp": getattr(getattr(yt_dlp, "version", None), "__version__", None) if yt_dlp else None,
        "paths": {
            "base": str(config.BASE_DIR),
            "uploads": str(config.UPLOAD_DIR),
            "outputs": str(config.OUTPUT_DIR),
            "temp": str(config.TEMP_DIR),
        },
        "sizes": {
            "uploads": _dir_size(config.UPLOAD_DIR),
            "outputs": _dir_size(config.OUTPUT_DIR),
            "temp": _dir_size(config.TEMP_DIR),
        },
        "disk": disk,
        "settings": config.load_settings(),
        "tasks": manager.stats(),
        "limits": {
            "max_upload": effective_upload_bytes(),
            "max_upload_human": ff.human_size(effective_upload_bytes()),
            "resources": config.resource_limits(),
        },
    }


@app.get("/api/status")
def api_status():
    return jsonify(build_status())


@app.get("/api/settings")
def api_get_settings():
    return jsonify({"settings": config.load_settings(), "status": build_status()})


@app.post("/api/settings")
def api_save_settings():
    data = _json_body()
    allowed = {key: data[key] for key in config.DEFAULT_SETTINGS if key in data}
    settings = config.save_settings(allowed)
    effective = config.resource_limits()
    manager.set_max_workers(effective["max_workers"])
    app.config["MAX_CONTENT_LENGTH"] = effective["max_upload_bytes"]
    ffmpeg_manager.refresh()
    _tool_cache["at"] = 0
    notice = None
    if WAITRESS_BODY_CAP is not None and effective["max_upload_bytes"] > WAITRESS_BODY_CAP:
        notice = (
            f"Giới hạn tải lên {ff.human_size(effective['max_upload_bytes'])} sẽ áp dụng đầy đủ sau khi "
            f"khởi động lại VideoLab; máy chủ hiện tại vẫn chặn ở {ff.human_size(WAITRESS_BODY_CAP)}."
        )
    return jsonify({
        "settings": settings,
        "status": build_status(force=True),
        "notice": notice,
        # Effective cap after the save, so the page can refresh its meta tags
        # without a reload (the waitress cap may still be lower).
        "max_upload_bytes": effective_upload_bytes(),
        "max_upload_human": ff.human_size(effective_upload_bytes()),
    })


@app.post("/api/system/open-folder")
def api_open_folder():
    data = _json_body()
    target = str(data.get("target") or "outputs")
    mapping = {
        "uploads": config.UPLOAD_DIR,
        "outputs": config.OUTPUT_DIR,
        "temp": config.TEMP_DIR,
        "base": config.BASE_DIR,
    }
    path = mapping.get(target)
    if not path:
        raise ApiError("Thư mục không hợp lệ")
    path.mkdir(parents=True, exist_ok=True)
    try:
        if os.name == "nt":
            os.startfile(str(path))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception as exc:  # noqa: BLE001
        raise ApiError(f"Không mở được thư mục: {exc}") from exc
    return jsonify({"opened": str(path)})


@app.post("/api/system/cleanup")
def api_cleanup():
    data = _json_body()
    scope = str(data.get("scope") or "temp")
    hours = _as_int(data.get("hours"), config.load_settings()["cleanup_hours"])
    hours = max(1, min(24 * 30, hours))
    if scope == "temp":
        removed = config.cleanup_temp(hours)
        return jsonify({"removed": removed, "scope": scope, "message": f"Đã dọn {removed} mục trong temp"})
    if scope == "uploads":
        if any(t["status"] in ("queued", "running") for t in manager.list(limit=300)):
            raise ApiError("Không thể dọn uploads khi có tác vụ đang chạy")
        cutoff = time.time() - hours * 3600
        removed = 0
        for path in config.UPLOAD_DIR.iterdir():
            try:
                if path.is_file() and path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed += 1
            except OSError:
                continue
        return jsonify({"removed": removed, "scope": scope, "message": f"Đã xóa {removed} tệp upload cũ"})
    if scope == "outputs":
        if not _as_bool(data.get("confirm"), False):
            raise ApiError("Phải xác nhận trước khi xóa file đầu ra cũ")
        if any(t["status"] in ("queued", "running") for t in manager.list(limit=300)):
            raise ApiError("Không thể dọn outputs khi có tác vụ đang chạy")
        hours = max(1, min(24 * 90, _as_int(data.get("hours"), config.load_settings()["output_retention_hours"])))
        cutoff = time.time() - hours * 3600
        removed = 0
        for path in config.OUTPUT_DIR.iterdir():
            try:
                if path.is_file() and path.name != ".gitkeep" and path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed += 1
            except OSError:
                continue
        return jsonify({"removed": removed, "scope": scope, "message": f"Đã xóa {removed} file đầu ra cũ"})
    raise ApiError("Phạm vi dọn dẹp không hợp lệ")


# --------------------------------------------------------------------------- #
# Errors
# --------------------------------------------------------------------------- #
@app.errorhandler(ApiError)
def handle_api_error(exc: ApiError):
    return jsonify({"error": exc.message}), exc.status


@app.errorhandler(TaskQueueFull)
def handle_task_queue_full(exc: TaskQueueFull):
    return jsonify({"error": str(exc)}), 429


@app.errorhandler(413)
def handle_too_large(_exc):
    return jsonify({"error": f"Tệp quá lớn. Giới hạn hiện tại là {ff.human_size(effective_upload_bytes())}."}), 413


@app.errorhandler(404)
def handle_not_found(exc):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Không tìm thấy endpoint hoặc tệp"}), 404
    return render_template("404.html", active="", page_title="404", page_subtitle="Không tìm thấy trang"), 404


@app.errorhandler(Exception)
def handle_exception(exc):
    if isinstance(exc, ApiError):
        return handle_api_error(exc)
    if isinstance(exc, HTTPException):
        return exc
    app.logger.error("Unhandled error: %s\n%s", exc, traceback.format_exc())
    if os.environ.get("VIDEOLAB_DEBUG") == "1":
        detail = str(exc) or "Lỗi máy chủ nội bộ"
    else:
        detail = "Lỗi máy chủ nội bộ. Bật VIDEOLAB_DEBUG=1 để xem chi tiết trong log."
    if request.path.startswith("/api/"):
        return jsonify({"error": detail}), 500
    return render_template("404.html", active="", page_title="Lỗi", page_subtitle="Đã xảy ra lỗi. Kiểm tra log trong thư mục logs/."), 500


@app.after_request
def add_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Content-Security-Policy", "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
    response.headers.setdefault("Server", "VideoLab")
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    if request.path != "/health":
        app.logger.info("%s %s -> %s", request.method, request.path, response.status_code)
    return response


@app.get("/health")
def health():
    # Minimal, production-safe response: no task data, paths or dependency details.
    return jsonify({"ok": True})


atexit.register(manager.shutdown)


def _startup() -> None:
    ffmpeg_manager.refresh()
    if auth.enabled() and not auth.ensure_admin():
        app.logger.warning(
            "Authentication is enabled but VIDEOLAB_ADMIN_USERNAME / VIDEOLAB_ADMIN_PASSWORD are not set. "
            "Create the first admin before exposing this service."
        )
    try:
        removed = config.cleanup_temp()
        if removed:
            print(f"[VideoLab] Cleaned {removed} stale temp entries")
    except Exception as exc:  # noqa: BLE001 - log but do not block startup
        app.logger.warning("Temp cleanup skipped: %s", exc)
    status = ffmpeg_manager.startup_status()
    for key in ("ffmpeg", "ffprobe"):
        info = status[key]
        label = "OK" if info["available"] else "NOT FOUND"
        print(f"[VideoLab] {key.capitalize()}: {label} {info.get('version') or ''}")
        if info["available"]:
            app.logger.info("%s: %s (%s)", key.capitalize(), info["path"], info["version"])
        else:
            app.logger.warning("%s unavailable. %s", key.capitalize(), status["hint"])
    caps = status["capabilities"]
    if caps.get("ok"):
        print("[VideoLab] FFmpeg capabilities: OK")
    else:
        missing = caps.get("missing_encoders", []) + caps.get("missing_decoders", []) + caps.get("missing_filters", [])
        print(f"[VideoLab] FFmpeg capabilities: LIMITED ({', '.join(missing[:6])})")


_startup()


if __name__ == "__main__":
    settings = config.load_settings()
    port = int(os.environ.get("PORT") or os.environ.get("VIDEOLAB_PORT") or 10000)
    host = os.environ.get("VIDEOLAB_HOST", "127.0.0.1")
    url = f"http://127.0.0.1:{port}"
    if host == "127.0.0.1" and settings.get("open_browser", True) and os.environ.get("VIDEOLAB_NO_BROWSER") != "1":
        def open_when_ready():
            import socket
            for _ in range(100):
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                        webbrowser.open(url)
                        return
                except OSError:
                    time.sleep(0.2)
            print(f"[VideoLab] Could not open the browser automatically. Please visit {url}")

        threading.Thread(target=open_when_ready, daemon=True).start()
    print(f"[VideoLab] Running at {url}")
    try:
        from waitress import serve
        WAITRESS_BODY_CAP = config.max_upload_bytes()
        serve(
            app, host=host, port=port, threads=8,
            max_request_body_size=WAITRESS_BODY_CAP,
            channel_timeout=900,
        )
    except ImportError:
        app.run(host=host, port=port, threaded=True, debug=False)
