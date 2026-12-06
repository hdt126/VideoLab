"""Video downloader: MP4 video or MP3 audio only (public / permitted sources).

All technical format selection stays inside yt-dlp. The public API accepts only
``output_type='mp4'`` or ``output_type='mp3'`` and an optional quality tier.
Every successful result is verified with FFprobe before being reported as done.
"""
from __future__ import annotations

import importlib.util
import ipaddress
import logging
import os
import platform
import re
import shutil
import socket
import subprocess
import threading
import time
from datetime import datetime, timezone
from importlib import metadata as importlib_metadata
from pathlib import Path
from urllib.parse import urlparse

import config
from backend import ffmpeg_manager, ffmpeg_utils as ff
from backend.storage import storage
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
_YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtube-nocookie.com", "www.youtube-nocookie.com", "youtu.be"}
_MIN_DENO = (2, 3, 0)
_MIN_NODE = (22, 0, 0)
_ANALYSIS_TTL = 300
_ANALYSIS_CACHE: dict[str, tuple[float, dict]] = {}
_ANALYSIS_LOCK = threading.Lock()
_RUNTIME_CACHE_TTL = 60
_RUNTIME_CACHE: dict[str, tuple[float, dict]] = {}
_RUNTIME_CACHE_LOCK = threading.Lock()
_HTTP_STATUS_RE = re.compile(r"\b(?:HTTP(?:\s+Error)?|status(?:\s+code)?)[\s:=]*([1-5]\d{2})\b", re.IGNORECASE)
_LAST_ERROR_TTL = 24 * 60 * 60
_LAST_ERROR_LOCK = threading.Lock()
_LAST_ERROR: dict[str, tuple[float, dict]] = {}
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_SECRET_RE = re.compile(
    r"(?i)\b(cookie|set-cookie|authorization|proxy-authorization|cookiefile)\b\s*[:=]\s*\S+"
)
_BEARER_RE = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]+")

logger = logging.getLogger(__name__)


class DownloadCancelled(Exception):
    pass


def _require_ytdlp():
    if yt_dlp is None:
        raise RuntimeError('Chưa cài yt-dlp. Chạy: pip install -U "yt-dlp[default]"')
    return yt_dlp


def _version_tuple(text: str) -> tuple[int, ...]:
    """Extract a semantic version from Deno/Node version output.

    Deno prefixes versions with "deno " and Node commonly prefixes them with
    "v"; accepting those prefixes is important for the runtime readiness check.
    """
    match = re.search(r"(?<!\d)(\d+(?:\.\d+){1,3})(?!\d)", str(text or ""))
    if not match:
        return ()
    try:
        return tuple(int(part) for part in match.group(1).split("."))
    except ValueError:
        return ()


def _runtime_version(binary: str) -> tuple[int, ...]:
    try:
        proc = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ()
    if proc.returncode != 0:
        return ()
    first = (proc.stdout or "").splitlines()
    return _version_tuple(first[0] if first else "")


def js_runtime_status() -> dict:
    """Report whether a supported JS runtime for yt-dlp-ejs is available."""
    deno = shutil.which("deno")
    if deno:
        version = _runtime_version(deno)
        if version >= _MIN_DENO:
            return {"available": True, "runtime": "deno", "version": ".".join(map(str, version))}
    node = shutil.which("node")
    if node:
        version = _runtime_version(node)
        if version >= _MIN_NODE:
            return {"available": True, "runtime": "node", "version": ".".join(map(str, version))}
    return {"available": False, "runtime": None, "version": None}


def _package_version(name: str) -> str | None:
    """Return an installed package version without importing the package."""
    try:
        return importlib_metadata.version(name)
    except Exception:  # noqa: BLE001 - diagnostics must never break the app
        return None


def _runtime_executes(binary: str, runtime: str) -> bool:
    """Verify the runtime can execute a trivial script, not just print a version."""
    command = [binary, "eval", "console.log('ok')"] if runtime == "deno" else [binary, "-e", "console.log('ok')"]
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0 and "ok" in (proc.stdout or "")


def _runtime_info(runtime: str, minimum: tuple[int, ...]) -> dict:
    binary = shutil.which(runtime)
    if not binary:
        return {"found": False, "path": None, "version": None, "meets_minimum": False, "executes": False}
    version_tuple = _runtime_version(binary)
    return {
        "found": True,
        "path": binary,
        "version": ".".join(map(str, version_tuple)) if version_tuple else None,
        "meets_minimum": version_tuple >= minimum,
        "executes": _runtime_executes(binary, runtime),
    }


def cookie_file() -> Path | None:
    """Optional Netscape cookie file, never logged or exposed by the API.

    ``VIDEOLAB_COOKIE_FILE`` supports a Render Secret File (for example
    ``/etc/secrets/cookies.txt``). The project-local ``cookies.txt`` remains a
    backwards-compatible fallback. Missing files are ignored safely.
    """
    candidates: list[Path] = []
    configured = (os.environ.get("VIDEOLAB_COOKIE_FILE") or "").strip()
    if configured:
        candidates.append(Path(configured).expanduser())
    candidates.append(config.BASE_DIR / "cookies.txt")
    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate)
        if key in seen:
            continue
        seen.add(key)
        try:
            if candidate.is_file() and candidate.stat().st_size > 0:
                return candidate
        except OSError:
            continue
    return None


def cookie_status() -> dict:
    """Safe cookie metadata: configured/source/filename only, never contents."""
    configured = (os.environ.get("VIDEOLAB_COOKIE_FILE") or "").strip()
    env_path = Path(configured).expanduser() if configured else None
    env_exists = False
    if env_path is not None:
        try:
            env_exists = env_path.is_file() and env_path.stat().st_size > 0
        except OSError:
            env_exists = False
    path = cookie_file()
    if path is None:
        return {
            "configured": False,
            "source": "env_missing" if configured else "none",
            "filename": env_path.name if env_path else None,
            "env_missing": bool(configured),
        }
    source = "env" if configured and path == env_path else "project"
    return {
        "configured": True,
        "source": source,
        "filename": path.name,
        "env_missing": bool(configured and not env_exists),
    }


def _safe_commit() -> str | None:
    """Expose only a plain git SHA from hosting environment variables."""
    for key in ("RENDER_GIT_COMMIT", "GIT_COMMIT", "SOURCE_VERSION"):
        value = (os.environ.get(key) or "").strip()
        if re.fullmatch(r"[0-9a-fA-F]{7,40}", value):
            return value.lower()
    return None


def _runtime_diagnostics_uncached() -> dict:
    status = js_runtime_status()
    ejs_available = importlib.util.find_spec("yt_dlp_ejs") is not None
    deno = _runtime_info("deno", _MIN_DENO)
    node = _runtime_info("node", _MIN_NODE)
    cookies = cookie_status()
    warnings: list[str] = []
    if not status["available"]:
        if deno["found"] and not deno["meets_minimum"]:
            warnings.append("Deno was found but its version could not be verified or is below 2.3.0.")
        elif deno["found"] and not deno["executes"]:
            warnings.append("Deno was found but cannot execute JavaScript.")
        elif not deno["found"] and not node["found"]:
            warnings.append("No Deno or Node runtime was found on PATH.")
    if not ejs_available:
        warnings.append("yt-dlp-ejs is not installed; install yt-dlp[default].")
    if cookies.get("env_missing"):
        warnings.append("VIDEOLAB_COOKIE_FILE is set but no readable cookie file was found.")
    return {
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "yt_dlp": getattr(getattr(yt_dlp, "version", None), "__version__", None),
        "yt_dlp_ejs": _package_version("yt-dlp-ejs"),
        "deno": deno,
        "node": node,
        "js_runtime": status,
        "ejs_available": ejs_available,
        "youtube_ready": bool(status["available"] and ejs_available),
        "cookies": cookies,
        "extractor": {
            "js_runtimes": ["deno", "node"],
            "extractor_args": {},
            "cookiefile": bool(cookies["configured"]),
            "noplaylist": True,
            "socket_timeout": 30,
            "retries": 3,
            "extractor_retries": 2,
        },
        "environment": {
            "cloud": config.is_cloud(),
            "render": bool(os.environ.get("RENDER") or os.environ.get("RENDER_SERVICE_ID")),
            "commit": _safe_commit(),
            "platform": platform.system(),
            "machine": platform.machine(),
        },
        "warnings": warnings,
        "last_error": last_error(),
    }


def runtime_diagnostics(force: bool = False) -> dict:
    """Return safe, structured runtime diagnostics (no cookies or secrets)."""
    now = time.time()
    with _RUNTIME_CACHE_LOCK:
        cached = _RUNTIME_CACHE.get("all")
        if cached and not force and now - cached[0] < _RUNTIME_CACHE_TTL:
            data = dict(cached[1])
        else:
            data = _runtime_diagnostics_uncached()
            _RUNTIME_CACHE["all"] = (now, dict(data))
    # last_error is in-memory and cheap: always read it live so a fresh
    # failure is visible immediately instead of waiting out the cache TTL.
    data["last_error"] = last_error()
    return data


def _is_youtube_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    return host in _YOUTUBE_HOSTS or host.endswith(".youtube.com")


def _require_youtube_runtime(url: str) -> None:
    """Fail early with actionable guidance when YouTube prerequisites are absent."""
    if not _is_youtube_url(url):
        return
    status = js_runtime_status()
    ejs_available = importlib.util.find_spec("yt_dlp_ejs") is not None
    if status["available"] and ejs_available:
        return
    if not status["available"] and not ejs_available:
        detail = (
            "YouTube cần yt-dlp[default] và JavaScript runtime. "
            "Cài: pip install -U \"yt-dlp[default]\"; cài Deno >=2.3 từ https://deno.com (hoặc Node >=22)."
        )
    elif not status["available"]:
        detail = "Đã có yt-dlp-ejs nhưng thiếu JavaScript runtime. Cài Deno >=2.3 từ https://deno.com."
    else:
        detail = 'Đã có JavaScript runtime nhưng thiếu yt-dlp-ejs. Cài: pip install -U "yt-dlp[default]".'
    raise RuntimeError(detail)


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
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise ValueError("URL trỏ tới địa chỉ nội bộ không được phép. Chỉ tải từ nguồn công khai.")


def validate_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        raise ValueError("Hãy nhập URL video")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("URL không hợp lệ (chỉ hỗ trợ http/https)")
    if parsed.username or parsed.password:
        raise ValueError("URL không được chứa thông tin đăng nhập")
    _ensure_public_url(parsed)
    return url


def _base_opts() -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "socket_timeout": 30,
        "extractor_retries": 1,
        "retries": 1,
        "noplaylist": True,
        "ffmpeg_location": ffmpeg_manager.ffmpeg_dir(),
        "windowsfilenames": True,
        "ignoreerrors": False,
        "no_color": True,
        # Deno is enabled by default; Node is an explicit fallback. Unavailable
        # runtimes are ignored by yt-dlp.
        # yt-dlp API expects a dict: runtime name -> runtime config.
        "js_runtimes": {"deno": {}, "node": {}},
    }
    cookies = cookie_file()
    if cookies is not None:
        opts["cookiefile"] = str(cookies)
    return opts


ERROR_MESSAGES = {
    "ip_blocked": (
        "YouTube từ chối phản hồi player từ IP của máy chủ (thường gặp trên cloud/hosting). "
        "Đây là giới hạn phía YouTube, không phải lỗi cài đặt. Thử mạng khác hoặc cookie hợp lệ qua Render Secret File."
    ),
    "player_response": (
        "YouTube không trả player response cho máy chủ này. Runtime (yt-dlp/Deno/EJS) đã sẵn sàng, "
        "nên khả năng cao do YouTube chặn IP máy chủ hosting. Xem Lỗi gần nhất trong Chẩn đoán YouTube rồi thử lại."
    ),
    "js_runtime": (
        'Thiếu JavaScript runtime cho YouTube. Cài "yt-dlp[default]" và Deno >=2.3 '
        "từ https://deno.com (hoặc Node >=22), rồi thử lại. Các công cụ khác vẫn dùng được."
    ),
    "ejs": (
        "Thiếu bộ giải challenge yt-dlp-ejs. Cài/cập nhật: "
        'pip install -U "yt-dlp[default]". Không cần cài riêng phiên bản EJS.'
    ),
    "ffmpeg": (
        "FFmpeg/FFprobe chưa sẵn sàng. Kiểm tra Settings → Thư mục FFmpeg hoặc "
        "biến FFMPEG_PATH/FFPROBE_PATH, rồi thử lại."
    ),
    "bot": (
        "Nguồn yêu cầu xác minh đăng nhập/chống bot. Thử lại sau hoặc dùng cookies.txt "
        "(định dạng Netscape) đặt trong thư mục VideoLab."
    ),
    "private": "Video ở chế độ riêng tư, không thể tải.",
    "drm": "Nội dung được bảo vệ DRM. VideoLab không vượt qua DRM.",
    "unavailable": "Video không còn khả dụng hoặc đã bị gỡ.",
    "unsupported": "URL này không được hỗ trợ. Hãy dùng link công khai hợp lệ.",
    "http_429": (
        "Nguồn đang giới hạn tần suất từ IP máy chủ (HTTP 429). Chờ 15–30 phút rồi thử lại; "
        "nếu vẫn lỗi, IP hosting đang bị chặn — dùng mạng khác hoặc cookie hợp lệ. "
        'Dòng "PO Token Providers: none" (nếu có) chỉ là thông tin, không phải lỗi.'
    ),
    "forbidden": "Nguồn từ chối truy cập (HTTP 403). Kiểm tra quyền truy cập hoặc thử lại sau.",
    "not_found": "Không tìm thấy nguồn hoặc file đã bị xóa. Kiểm tra lại URL rồi thử lại.",
    "dns": "Không phân giải được tên miền của nguồn (DNS). Kiểm tra mạng/DNS của máy chủ rồi thử lại.",
    "network": "Không kết nối được tới nguồn (mạng/firewall/egress). Kiểm tra kết nối của máy chủ rồi thử lại.",
    "format": "Định dạng đã chọn không còn khả dụng. Hãy phân tích lại video.",
    "timeout": "Kết nối tới nguồn bị quá thời gian. Kiểm tra mạng rồi thử lại.",
}


_IP_BLOCK_NEEDLES = (
    "ip is likely being blocked",
    "player responses are invalid",
    "blocked by youtube",
)
_RUNTIME_CATEGORIES = {"js_runtime", "ejs", "player_response"}


_RATE_LIMIT_NEEDLES = ("http error 429", "http 429", "too many requests", "rate limit")


def _has_rate_limit_hint(text: str) -> bool:
    low = str(text or "").lower()
    return any(needle in low for needle in _RATE_LIMIT_NEEDLES)


def _has_ip_block_hint(text: str) -> bool:
    low = str(text or "").lower()
    return any(needle in low for needle in _IP_BLOCK_NEEDLES)


def classify_error(message: str) -> str:
    low = str(message or "").lower()
    checks = (
        ("ip_blocked", _IP_BLOCK_NEEDLES),
        # Explicit HTTP status codes are more specific than the generic
        # "Failed to extract any player response" text that often wraps them.
        ("http_429", _RATE_LIMIT_NEEDLES),
        ("forbidden", ("http error 403", "403 forbidden", "access denied", "forbidden")),
        ("not_found", ("http error 404", "file not found")),
        ("player_response", ("failed to extract any player response", "player response", "player_response")),
        ("js_runtime", ("javascript runtime", "js runtime", "deno", "node.js")),
        ("ejs", ("yt-dlp-ejs", "challenge solver", "ejs")),
        ("ffmpeg", ("ffmpeg", "ffprobe")),
        ("bot", ("sign in to confirm", "not a bot", "captcha")),
        ("private", ("private video",)),
        ("drm", ("drm", "protected content")),
        ("format", ("requested format", "no such format")),
        ("unavailable", ("video unavailable", "removed", "has been removed")),
        ("unsupported", ("unsupported url",)),
        ("dns", (
            "temporary failure in name resolution", "name or service not known",
            "getaddrinfo", "nodename nor servname", "no address associated with hostname",
        )),
        ("network", (
            "connection refused", "connection reset", "network is unreachable", "no route to host",
            "failed to establish a new connection", "certificate verify failed", "ssl:",
            "unable to download webpage", "remote end closed connection",
        )),
        ("timeout", ("timed out", "timeout", "read timeout", "connect timeout")),
    )
    for category, needles in checks:
        if any(needle in low for needle in needles):
            return category
    return "unknown"


def _extract_http_status(message: str) -> int | None:
    match = _HTTP_STATUS_RE.search(str(message or ""))
    return int(match.group(1)) if match else None


def classify_error_with_context(message: str, context: str = "") -> str:
    """Classify a failure, using yt-dlp warnings to detect IP blocks and 429s.

    yt-dlp often raises the generic ``Failed to extract any player response``
    error, while the concrete reason (``All player responses are invalid. Your
    IP is likely being blocked by Youtube`` or ``HTTP Error 429: Too Many
    Requests``) is only emitted as a warning. Checking that warning lets
    VideoLab explain the real cause instead of blaming a missing dependency.
    Other categories keep using the raised message so a stale warning cannot
    override an explicit error.
    """
    category = classify_error(message)
    if category != "ip_blocked" and _has_ip_block_hint(context):
        return "ip_blocked"
    if category in ("player_response", "unknown") and _has_rate_limit_hint(context):
        return "http_429"
    return category


def _sanitize_error(message: str) -> str:
    """Return a short log-safe error string without cookies or URL queries."""
    text = _ANSI_RE.sub("", str(message or ""))
    text = _BEARER_RE.sub(r"\1 [redacted]", text)
    text = _SECRET_RE.sub(r"\1=[redacted]", text)
    text = re.sub(r"(https?://[^\s?#]+)\?[^\s]*", r"\1?[redacted]", text)
    text = " ".join(text.split()).strip()
    return text[:300]


class _CaptureLogger:
    """Collect yt-dlp messages for classification without leaking secrets."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def _add(self, message) -> None:
        text = _sanitize_error(message)
        if text and text not in self.lines:
            self.lines.append(text)

    def debug(self, message) -> None:
        text = str(message or "")
        if text.startswith("[debug] "):
            return
        self._add(text)

    info = debug
    warning = _add
    error = _add

    def context(self) -> str:
        return " | ".join(self.lines[-15:])


class DownloadError(RuntimeError):
    """Failure carrying safe, structured diagnostics for logs and the API."""

    def __init__(self, message: str, *, category: str = "unknown", http_status: int | None = None, context: str = ""):
        super().__init__(message)
        self.category = category
        self.http_status = http_status
        self.context = context

    def diagnostics(self) -> dict:
        return {
            "category": self.category,
            "http_status": self.http_status,
            "ip_blocked": self.category == "ip_blocked",
            "runtime_related": self.category in _RUNTIME_CATEGORIES,
            "safe_context": _sanitize_error(self.context),
        }


def error_details(message: str, context: str = "") -> dict:
    """Structured, non-secret diagnostics for logs and API responses."""
    category = classify_error_with_context(message, context)
    return {
        "category": category,
        "http_status": _extract_http_status(f"{message}\n{context}"),
        "ip_blocked": category == "ip_blocked",
        "runtime_related": category in _RUNTIME_CATEGORIES,
        "safe_message": _sanitize_error(message),
        "safe_context": _sanitize_error(context),
    }


def record_last_error(operation: str, exc: Exception, context: str = "") -> dict:
    """Remember the most recent extract/download failure (sanitized, in memory).

    The entry is sanitized through ``_sanitize_error`` and holds no secrets, so
    it can be surfaced on the diagnostics page safely. It helps read the real
    cause on hosting terminals where shell log access is unavailable.
    """
    details = error_details(str(exc), context)
    entry = {
        "operation": operation,
        "category": details["category"],
        "http_status": details["http_status"],
        "ip_blocked": details["ip_blocked"],
        "runtime_related": details["runtime_related"],
        "message": details["safe_message"],
        "context": details["safe_context"],
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    with _LAST_ERROR_LOCK:
        _LAST_ERROR["last"] = (time.time(), entry)
    return entry


def last_error() -> dict | None:
    """Return the sanitized last failure, or None when absent or expired."""
    with _LAST_ERROR_LOCK:
        cached = _LAST_ERROR.get("last")
        if not cached:
            return None
        stamp, entry = cached
    if time.time() - stamp > _LAST_ERROR_TTL:
        with _LAST_ERROR_LOCK:
            _LAST_ERROR.pop("last", None)
        return None
    return dict(entry)


def _log_failure(operation: str, exc: Exception, context: str = "") -> DownloadError:
    """Log one sanitized failure line and return a classified DownloadError."""
    record_last_error(operation, exc, context)
    details = error_details(str(exc), context)
    logger.warning(
        "Downloader %s failed [%s] http_status=%s ip_blocked=%s runtime_related=%s: %s",
        operation,
        details["category"],
        details["http_status"],
        details["ip_blocked"],
        details["runtime_related"],
        details["safe_message"],
    )
    if details["safe_context"]:
        logger.warning("Downloader %s context: %s", operation, details["safe_context"])
    return DownloadError(
        friendly_error(str(exc), context=context),
        category=details["category"],
        http_status=details["http_status"],
        context=context,
    )


def friendly_error(message: str, context: str = "") -> str:
    """Return a short, Vietnamese, non-technical message for the UI."""
    category = classify_error_with_context(message, context)
    if category in ERROR_MESSAGES:
        return ERROR_MESSAGES[category]
    text = " ".join(str(message or "").split()).strip()
    if not text:
        return "Không phân tích/tải được nguồn này. Vui lòng thử lại."
    if len(text) > 160:
        text = text[:157] + "…"
    return "Không phân tích/tải được nguồn này. Chi tiết: " + text


# Backwards-compatible internal name used throughout this module.
_friendly_error = friendly_error


def _extract_info(url: str) -> dict:
    _require_youtube_runtime(url)
    ytdlp = _require_ytdlp()
    opts = _base_opts()
    opts["skip_download"] = True
    capture = _CaptureLogger()
    opts["logger"] = capture
    try:
        with ytdlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:  # noqa: BLE001
        raise _log_failure("extract", exc, capture.context()) from exc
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
    """Analyze without downloading. Results are cached briefly to avoid slow repeats."""
    url = validate_url(url)
    now = time.time()
    with _ANALYSIS_LOCK:
        cached = _ANALYSIS_CACHE.get(url)
        if cached and now - cached[0] < _ANALYSIS_TTL:
            return dict(cached[1])

    info = _extract_info(url)
    rows = _format_rows(info)
    heights = _source_heights(info, url)
    duration = float(info.get("duration") or 0)
    result = {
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
    with _ANALYSIS_LOCK:
        _ANALYSIS_CACHE[url] = (now, dict(result))
    return result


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
    info: dict | None = None,
) -> dict:
    """Download one public source to a verified MP4 or MP3 file."""
    url = validate_url(url)
    output_type = validate_output_type(output_type)
    quality = validate_quality_value(quality)

    ffmpeg_manager.require_ffmpeg()
    ffmpeg_manager.require_ffprobe()
    if storage.is_low():
        raise RuntimeError("Ổ đĩa gần đầy. Hãy giải phóng dung lượng trước khi tải.")

    # Use pre-extracted info if valid
    if info and info.get("webpage_url") == url:
        pass
    else:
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
        capture = _CaptureLogger()
        opts["logger"] = capture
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
            raise _log_failure("download", exc, capture.context()) from exc

        if task.cancelled:
            raise TaskCancelled()
        files = _collect_files(tmpdir)
        if not files:
            raise RuntimeError("Tải xong nhưng không tìm thấy tệp dữ liệu. Kiểm tra nguồn và dung lượng ổ đĩa.")
        if storage.is_low():
            raise RuntimeError("Ổ đĩa gần đầy sau khi tải. Không thể tạo file đầu ra.")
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


PROBE_URL = "https://www.youtube.com/watch?v=jNQXAC9IVRw"
_PROBE_COOLDOWN = 30
_PROBE_LOCK = threading.Lock()
_PROBE_STATE: dict[str, float] = {}
_MAX_PROBE_LINES = 40


class ProbeBusy(RuntimeError):
    """Raised when the deep probe was requested again too soon."""

    def __init__(self, retry_after: int):
        super().__init__(f"Chẩn đoán sâu vừa chạy. Thử lại sau khoảng {retry_after} giây.")
        self.retry_after = retry_after


class _ProbeLogger(_CaptureLogger):
    """Capture only the yt-dlp debug lines that explain a player refusal.

    yt-dlp emits per-client playability status, JS-challenge and EJS messages
    through ``write_debug`` (only when ``verbose`` is on). Keeping that subset
    shows *why* YouTube answered without a player response while still avoiding
    a full noisy trace.
    """

    _KEEP = (
        "player response", "playability", "js challenge", "challenge",
        "ejs", "deno", "nsig", "po token", "po_token", "sign in",
        "not a bot", "consent", "unavailable", "age-restricted", "age restricted",
        "403", "429", "signature", "player client", "player_client",
    )

    def debug(self, message) -> None:
        text = str(message or "")
        if text.startswith("[debug] "):
            body = text[len("[debug] ") :]
            low = body.lower()
            if any(needle in low for needle in self._KEEP):
                self._add(body)
            return
        self._add(text)


def reset_probe() -> None:
    """Clear the probe cooldown (used by tests)."""
    with _PROBE_LOCK:
        _PROBE_STATE.clear()


def probe_youtube(url: str | None = None) -> dict:
    """Run one verbose extraction and report why YouTube refused the request.

    Returns sanitized, filtered debug lines only. Never returns cookie or
    token contents. A cooldown prevents repeatedly hitting YouTube from the
    same worker.
    """
    target = validate_url(str(url or PROBE_URL))
    if not _is_youtube_url(target):
        raise ValueError("Chẩn đoán sâu chỉ hỗ trợ URL YouTube.")

    started = time.monotonic()
    capture = _ProbeLogger()
    info: dict | None = None
    error: Exception | None = None
    try:
        _require_youtube_runtime(target)
        ytdlp = _require_ytdlp()
        opts = _base_opts()
    except Exception as exc:  # noqa: BLE001 - reported as probe output, not raised
        error = exc
    else:
        # Arm the cooldown only when a real network request is about to run, so
        # a missing runtime does not block an immediate retry.
        now = time.monotonic()
        with _PROBE_LOCK:
            last = _PROBE_STATE.get("last", 0.0)
            remaining = _PROBE_COOLDOWN - (now - last)
            if last and remaining > 0:
                raise ProbeBusy(int(remaining) + 1)
            _PROBE_STATE["last"] = now
        try:
            opts.update({"skip_download": True, "verbose": True, "logger": capture})
            with ytdlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(target, download=False)
        except Exception as exc:  # noqa: BLE001 - the probe reports, never raises
            error = exc

    context = capture.context()
    if error is None and not info:
        error = RuntimeError("yt-dlp trả về thông tin rỗng (không có player response).")
    if error is not None:
        details = error_details(str(error), context)
        record_last_error("probe", error, context)
        ok = False
        message = friendly_error(str(error), context=context)
    else:
        details = {
            "category": "ok", "http_status": None, "ip_blocked": False,
            "runtime_related": False,
        }
        ok = True
        message = "YouTube trả player response bình thường."

    return {
        "ok": ok,
        "url": target,
        "title": (info or {}).get("title"),
        "category": details["category"],
        "http_status": details["http_status"],
        "ip_blocked": details["ip_blocked"],
        "runtime_related": details["runtime_related"],
        "message": message,
        "lines": capture.lines[-_MAX_PROBE_LINES:],
        "elapsed_ms": int((time.monotonic() - started) * 1000),
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def cleanup_partial(prefix: str) -> None:
    """Legacy helper kept for callers; temporary files now live under temp/."""
    for folder in (config.TEMP_DIR, config.OUTPUT_DIR):
        for path in folder.glob(f"{prefix}*"):
            try:
                if path.is_file():
                    path.unlink(missing_ok=True)
            except OSError:
                pass
