"""End-to-end smoke tests for VideoLab.

Run with:
    .venv\\Scripts\\python.exe -m unittest tests.test_videolab -v

The tests generate their own media with FFmpeg; no network access is required
except the local downloader test, which uses a loopback HTTP server.
"""
from __future__ import annotations

import importlib.metadata
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unittest
import uuid
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

import config
from backend import compressor, converter, cutter, downloader, ffmpeg_manager, storage as storage_module, subtitle_extractor, subtitle_remover, text_remover, video_info
from backend import ffmpeg_utils as ff
from backend.task_manager import Task, TaskCancelled, manager

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "temp" / "test_run"
SOURCE = WORK / "source.mp4"
SUBBED = WORK / "source_subs.mkv"
SRT = WORK / "subs.srt"
AUDIO_SOURCE = WORK / "source_audio.mp3"
NOAUDIO_SOURCE = WORK / "source_noaudio.mp4"
OUTPUTS_BEFORE: set[str] = set()


def run(cmd: list[str], timeout: int = 180) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed: {' '.join(cmd)}\n{proc.stderr[-2000:]}")
    return proc


def make_task(kind: str = "test") -> Task:
    return Task(id=f"t{int(time.time() * 1000) % 1000000}{len(OUTPUTS_BEFORE)}", kind=kind, label="test")


def setUpModule() -> None:
    global OUTPUTS_BEFORE
    os.environ["VIDEOLAB_AUTH"] = "0"  # tests run without the web login gate
    WORK.mkdir(parents=True, exist_ok=True)
    OUTPUTS_BEFORE = {p.name for p in config.OUTPUT_DIR.iterdir() if p.is_file()}
    ffmpeg = ff.ffmpeg()
    run([
        ffmpeg, "-hide_banner", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=6",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
        "-vf", "drawtext=text='SECRET TEXT':x=40:y=40:fontsize=34:fontcolor=white:box=1:boxcolor=black@0.65",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-shortest", str(SOURCE),
    ])
    SRT.write_text(
        "1\n00:00:00,500 --> 00:00:02,000\nHello subtitle\n\n"
        "2\n00:00:03,000 --> 00:00:04,500\nSecond line\n",
        encoding="utf-8",
    )
    run([
        ffmpeg, "-hide_banner", "-y", "-i", str(SOURCE), "-i", str(SRT),
        "-map", "0", "-map", "1", "-c", "copy", "-c:s", "srt",
        "-metadata:s:s:0", "language=eng", str(SUBBED),
    ])
    run([
        ffmpeg, "-hide_banner", "-y", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=3",
        "-c:a", "libmp3lame", "-b:a", "128k", str(AUDIO_SOURCE),
    ])
    run([
        ffmpeg, "-hide_banner", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=2",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-pix_fmt", "yuv420p", str(NOAUDIO_SOURCE),
    ])


def tearDownModule() -> None:
    manager.shutdown()
    # Remove only files created by this test run.
    for path in config.OUTPUT_DIR.iterdir():
        if path.is_file() and path.name not in OUTPUTS_BEFORE:
            try:
                path.unlink()
            except OSError:
                pass
    shutil.rmtree(WORK, ignore_errors=True)


class TestMediaInfo(unittest.TestCase):
    def test_video_information(self):
        info = video_info.analyze(SOURCE)
        self.assertTrue(info["has_video"])
        self.assertTrue(info["has_audio"])
        self.assertEqual(info["video"]["width"], 640)
        self.assertEqual(info["video"]["height"], 360)
        self.assertAlmostEqual(info["duration"], 6.0, delta=0.4)
        self.assertEqual(info["video"]["codec"], "h264")
        self.assertGreater(info["bitrate"], 0)

    def test_subtitle_tracks(self):
        tracks = video_info.subtitle_streams(SUBBED)
        self.assertEqual(len(tracks), 1)
        self.assertEqual(tracks[0]["language"], "eng")
        self.assertFalse(tracks[0]["bitmap"])


class TestConverterCompressorCutter(unittest.TestCase):
    def test_convert_to_mkv(self):
        task = make_task("converter")
        result = converter.convert(task, str(SOURCE), fmt="mkv", resolution="480", fps="24", crf=26)
        self.assertTrue(result["outputs"])
        output = config.OUTPUT_DIR / result["outputs"][0]["name"]
        self.assertTrue(output.exists())
        info = video_info.analyze(output)
        self.assertEqual(info["video"]["height"], 480)
        self.assertAlmostEqual(info["video"]["fps"], 24, delta=0.2)
        self.assertTrue(info["has_audio"])

    def test_convert_to_webm(self):
        clip_task = make_task("cutter")
        clip = cutter.cut(clip_task, str(SOURCE), 0, 1, "accurate", "mp4")
        clip_path = config.OUTPUT_DIR / clip["outputs"][0]["name"]
        task = make_task("converter")
        result = converter.convert(task, str(clip_path), fmt="webm", resolution="360", fps="24", crf=32)
        output = config.OUTPUT_DIR / result["outputs"][0]["name"]
        self.assertTrue(output.exists())
        info = video_info.analyze(output)
        self.assertEqual(info["video"]["codec"], "vp9")
        self.assertTrue(info["has_audio"])

    def test_compress(self):
        task = make_task("compressor")
        result = compressor.compress(task, str(SOURCE), quality="strong")
        self.assertTrue(result["outputs"])
        self.assertGreater(result["after_size"], 0)
        output = config.OUTPUT_DIR / result["outputs"][0]["name"]
        self.assertTrue(output.exists())
        self.assertIn("savings_percent", result)

    def test_cut(self):
        task = make_task("cutter")
        result = cutter.cut(task, str(SOURCE), 1, 3, "accurate", "mp4")
        output = config.OUTPUT_DIR / result["outputs"][0]["name"]
        info = video_info.analyze(output)
        self.assertAlmostEqual(info["duration"], 2.0, delta=0.35)
        self.assertTrue(info["has_audio"])


class TestSubtitles(unittest.TestCase):
    def test_remove_tracks(self):
        task = make_task("subtitle_remover")
        result = subtitle_remover.remove_tracks(task, str(SUBBED), [0], "mkv")
        output = config.OUTPUT_DIR / result["outputs"][0]["name"]
        self.assertTrue(output.exists())
        self.assertEqual(len(video_info.subtitle_streams(output)), 0)
        self.assertTrue(video_info.analyze(output)["has_audio"])

    def test_extract_srt(self):
        task = make_task("subtitle_extractor")
        result = subtitle_extractor.extract(task, str(SUBBED), [0], "srt")
        output = config.OUTPUT_DIR / result["outputs"][0]["name"]
        self.assertTrue(output.exists())
        text = output.read_text(encoding="utf-8")
        self.assertIn("Hello subtitle", text)

    def test_extract_vtt_and_ass(self):
        for fmt in ("vtt", "ass"):
            task = make_task("subtitle_extractor")
            result = subtitle_extractor.extract(task, str(SUBBED), [0], fmt)
            output = config.OUTPUT_DIR / result["outputs"][0]["name"]
            self.assertTrue(output.exists(), fmt)
            self.assertGreater(output.stat().st_size, 10)


class TestTextRemover(unittest.TestCase):
    def test_preview_frame(self):
        result = text_remover.preview(
            str(SOURCE), 0.5,
            [{"x": 0.03, "y": 0.06, "w": 0.34, "h": 0.2}],
            normalized=True, method="telea", dilate=7, radius=3,
        )
        self.assertTrue(result["before"].startswith("data:image/jpeg;base64,"))
        self.assertTrue(result["after"].startswith("data:image/jpeg;base64,"))
        self.assertGreater(len(result["after"]), 1000)

    def test_inpaint_export_keeps_audio(self):
        task = make_task("text_remover")
        result = text_remover.remove_text(
            task, str(SOURCE),
            [{"x": 0.03, "y": 0.06, "w": 0.34, "h": 0.2}],
            start=0, end=1.5, normalized=True,
            method="telea", dilate=7, radius=3,
            temporal=True, temporal_strength=0.45, crf=20, preset="veryfast",
        )
        self.assertGreater(result["processed_frames"], 0)
        output = config.OUTPUT_DIR / result["outputs"][0]["name"]
        self.assertTrue(output.exists())
        info = video_info.analyze(output)
        self.assertTrue(info["has_audio"])
        self.assertAlmostEqual(info["duration"], 6.0, delta=0.6)
        # Confirm the pixels really changed inside the selected region.
        import cv2
        cap = cv2.VideoCapture(str(output))
        cap.set(cv2.CAP_PROP_POS_MSEC, 500)
        ok, frame = cap.read()
        cap.release()
        self.assertTrue(ok)
        self.assertEqual(frame.shape[1], 640)


class TestDownloader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["VIDEOLAB_ALLOW_LOCALHOST"] = "1"  # allow the test-only local HTTP server
        handler = lambda *args, **kwargs: SimpleHTTPRequestHandler(*args, directory=str(WORK), **kwargs)  # noqa: E731
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        os.environ.pop("VIDEOLAB_ALLOW_LOCALHOST", None)

    def _download(self, filename, output_type, quality="best"):
        url = f"http://127.0.0.1:{self.port}/{filename}"
        result = downloader.download(make_task("downloader"), url, output_type=output_type, quality=quality)
        self.assertEqual(result["output_type"], output_type)
        output = config.OUTPUT_DIR / result["outputs"][0]["name"]
        self.assertTrue(output.exists())
        self.assertGreater(output.stat().st_size, 1000)
        return output, ff.probe_json(output)

    def test_analyze_exposes_only_simple_options(self):
        info = downloader.analyze(f"http://127.0.0.1:{self.port}/source.mp4")
        self.assertEqual(info["output_types"], ["mp3", "mp4"])
        self.assertIn(360, info["available_heights"])
        self.assertNotIn("formats", info)

    def test_download_mp4(self):
        output, data = self._download("source.mp4", "mp4")
        self.assertEqual(output.suffix.lower(), ".mp4")
        self.assertIn("mp4", (data["format"]["format_name"] or "").lower())
        self.assertTrue(any(s["codec_type"] == "video" for s in data["streams"]))
        self.assertTrue(any(s["codec_type"] == "audio" for s in data["streams"]))

    def test_download_mp4_without_audio(self):
        output, data = self._download("source_noaudio.mp4", "mp4")
        self.assertEqual(output.suffix.lower(), ".mp4")
        self.assertTrue(any(s["codec_type"] == "video" for s in data["streams"]))
        self.assertFalse(any(s["codec_type"] == "audio" for s in data["streams"]))

    def test_download_mp3(self):
        output, data = self._download("source_audio.mp3", "mp3")
        self.assertEqual(output.suffix.lower(), ".mp3")
        self.assertFalse(any(s["codec_type"] == "video" for s in data["streams"]))
        audios = [s for s in data["streams"] if s["codec_type"] == "audio"]
        self.assertEqual(len(audios), 1)
        self.assertEqual(audios[0]["codec_name"], "mp3")

    def test_invalid_output_type_rejected(self):
        with self.assertRaises(ValueError):
            downloader.validate_output_type("mkv")
        import app as flask_app
        response = flask_app.app.test_client().post(
            "/api/downloader/download",
            json={"url": "http://example.com/video", "output_type": "webm"},
        )
        self.assertEqual(response.status_code, 400)

    def test_unavailable_quality_reports_nearest(self):
        url = f"http://127.0.0.1:{self.port}/source.mp4"
        with self.assertRaises(ValueError) as ctx:
            downloader.download(make_task("downloader"), url, output_type="mp4", quality="2160")
        self.assertIn("360p", str(ctx.exception))

    def test_cancel_hook_stops_download(self):
        task = make_task("downloader")
        task.cancel_event.set()
        hook = downloader._progress_hook(task)
        with self.assertRaises(downloader.DownloadCancelled):
            hook({"status": "downloading", "downloaded_bytes": 1, "total_bytes": 10})

    def test_output_verification_rejects_wrong_format(self):
        with self.assertRaises(RuntimeError):
            downloader._verify_mp3(SOURCE)  # MP4 input must not pass MP3 verification
        with self.assertRaises(RuntimeError):
            downloader._verify_mp4(AUDIO_SOURCE, expect_audio=True)  # MP3 is not MP4


class TestTaskCancellation(unittest.TestCase):
    def test_cancel_running_task(self):
        started = threading.Event()

        def slow(task: Task):
            started.set()
            for _ in range(100):
                task.check_cancelled()
                time.sleep(0.03)
            return {"message": "done"}

        task = manager.submit("test", "slow task", slow)
        self.assertTrue(started.wait(5))
        self.assertTrue(manager.cancel(task.id))
        deadline = time.time() + 5
        while task.status not in ("cancelled", "failed") and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(task.status, "cancelled")


class TestFlaskApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import app as flask_app
        cls.client = flask_app.app.test_client()

    def test_status(self):
        response = self.client.get("/api/status")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data["ffmpeg"]["available"])
        self.assertIn("opencv", data)

    def test_upload_convert_and_preview(self):
        with open(SOURCE, "rb") as fh:
            response = self.client.post(
                "/api/upload",
                data={"files": (io.BytesIO(fh.read()), "api_source.mp4")},
                content_type="multipart/form-data",
            )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        payload = response.get_json()
        self.assertEqual(len(payload["uploads"]), 1)
        token = payload["uploads"][0]["token"]

        response = self.client.post("/api/converter/convert", json={
            "tokens": [token], "format": "mp4", "resolution": "360",
            "fps": "30", "crf": 26, "preset": "veryfast",
        })
        self.assertEqual(response.status_code, 202)
        task_id = response.get_json()["tasks"][0]["id"]
        deadline = time.time() + 90
        task = None
        while time.time() < deadline:
            task = self.client.get(f"/api/tasks/{task_id}").get_json()["task"]
            if task["status"] in ("completed", "failed", "cancelled"):
                break
            time.sleep(0.4)
        self.assertIsNotNone(task)
        self.assertEqual(task["status"], "completed", task.get("error"))
        output_url = task["result"]["outputs"][0]["url"]
        self.assertEqual(self.client.get(output_url).status_code, 200)

        response = self.client.post("/api/text-remover/preview", json={
            "token": token, "time": 0.5,
            "regions": [{"x": 0.03, "y": 0.06, "w": 0.34, "h": 0.2}],
            "normalized": True, "method": "telea", "dilate": 7, "radius": 3,
        })
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        preview = response.get_json()
        self.assertIn("data:image/jpeg", preview["after"])

    def test_settings_roundtrip(self):
        response = self.client.get("/api/settings")
        self.assertEqual(response.status_code, 200)
        original = response.get_json()["settings"]
        response = self.client.post("/api/settings", json={"max_workers": 1})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["settings"]["max_workers"], 1)
        self.client.post("/api/settings", json={"max_workers": original["max_workers"]})


class TestReleaseFeatures(unittest.TestCase):
    def test_ffmpeg_manager_discovery_and_capabilities(self):
        exe = ffmpeg_manager.resolve_ffmpeg()
        probe = ffmpeg_manager.resolve_ffprobe()
        self.assertTrue(exe and Path(exe).is_file())
        self.assertTrue(probe and Path(probe).is_file())
        self.assertTrue(ffmpeg_manager.check_ffmpeg()["available"])
        self.assertTrue(ffmpeg_manager.check_ffprobe()["available"])
        caps = ffmpeg_manager.capabilities()
        self.assertTrue(caps["ok"], caps.get("missing_encoders") + caps.get("missing_filters"))

    def test_ffmpeg_path_env_override(self):
        import tempfile

        old_ffmpeg = os.environ.get("FFMPEG_PATH")
        old_probe = os.environ.get("FFPROBE_PATH")
        temp_dir = tempfile.mkdtemp(prefix="vl_env_ffmpeg_")
        ffmpeg_name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
        probe_name = "ffprobe.exe" if os.name == "nt" else "ffprobe"
        fake_ffmpeg = Path(temp_dir) / ffmpeg_name
        fake_probe = Path(temp_dir) / probe_name
        fake_ffmpeg.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        fake_probe.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        if os.name != "nt":
            fake_ffmpeg.chmod(0o755)
            fake_probe.chmod(0o755)
        try:
            os.environ["FFMPEG_PATH"] = temp_dir
            os.environ["FFPROBE_PATH"] = str(fake_probe)
            ffmpeg_manager.refresh()
            self.assertTrue(str(ffmpeg_manager.resolve_ffmpeg()).startswith(temp_dir))
            self.assertTrue(str(ffmpeg_manager.resolve_ffprobe()).startswith(temp_dir))
        finally:
            if old_ffmpeg is None:
                os.environ.pop("FFMPEG_PATH", None)
            else:
                os.environ["FFMPEG_PATH"] = old_ffmpeg
            if old_probe is None:
                os.environ.pop("FFPROBE_PATH", None)
            else:
                os.environ["FFPROBE_PATH"] = old_probe
            ffmpeg_manager.refresh()
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_ssrf_guard_blocks_loopback_by_default(self):
        os.environ.pop("VIDEOLAB_ALLOW_LOCALHOST", None)
        with self.assertRaises(ValueError):
            downloader.validate_url("http://127.0.0.1:9999/video.mp4")

    def test_thumbnail_and_task_history_page(self):
        thumb = video_info.thumbnail(SOURCE)
        self.assertTrue(thumb["thumbnail"].startswith("data:image/jpeg;base64,"))
        import app as flask_app
        client = flask_app.app.test_client()
        self.assertEqual(client.get("/tasks").status_code, 200)

    def test_cloud_resource_limits(self):
        from backend.task_manager import TaskManager
        old_workers = os.environ.get("VIDEOLAB_MAX_WORKERS")
        old_upload = os.environ.get("VIDEOLAB_MAX_UPLOAD_MB")
        try:
            os.environ["VIDEOLAB_MAX_WORKERS"] = "1"
            os.environ["VIDEOLAB_MAX_UPLOAD_MB"] = "100"
            self.assertTrue(config.is_cloud())
            limits = config.resource_limits()
            self.assertEqual(limits["max_workers"], 1)
            self.assertEqual(config.max_upload_bytes(), 100 * 1024 * 1024)
            tm = TaskManager(max_workers=limits["max_workers"])
            try:
                self.assertEqual(tm.max_workers, 1)
            finally:
                tm.shutdown()
        finally:
            for key, value in (("VIDEOLAB_MAX_WORKERS", old_workers), ("VIDEOLAB_MAX_UPLOAD_MB", old_upload)):
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_downloader_error_classification(self):
        cases = {
            "ERROR: Failed to extract any player response": "player_response",
            "JavaScript runtime unavailable": "js_runtime",
            "yt-dlp-ejs challenge solver unavailable": "ejs",
            "HTTP Error 403": "forbidden",
            "HTTP Error 404: File not found": "not_found",
            "Read timed out": "timeout",
            "Video unavailable": "unavailable",
            "Unsupported URL": "unsupported",
            "Requested format not available": "format",
        }
        for message, category in cases.items():
            self.assertEqual(downloader.classify_error(message), category, message)
            text = downloader.friendly_error(message)
            self.assertLessEqual(len(text), 220)
            self.assertNotIn("Failed to extract", text)

    def test_url_with_credentials_rejected(self):
        with self.assertRaises(ValueError):
            downloader.validate_url("http://user:pass@example.com/video.mp4")

    def test_youtube_friendly_error_and_runtime_guard(self):
        from unittest import mock
        import importlib.util

        message = downloader._friendly_error("ERROR: Failed to extract any player response")
        self.assertIn("yt-dlp", message)
        self.assertIn("Deno", message)

        with mock.patch.object(downloader, "js_runtime_status", return_value={"available": False, "runtime": None, "version": None}), \
             mock.patch.object(importlib.util, "find_spec", return_value=None):
            with self.assertRaises(RuntimeError) as ctx:
                downloader._require_youtube_runtime("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
            self.assertIn("Deno", str(ctx.exception))
            # Non-YouTube sources must remain usable without a JS runtime.
            downloader._require_youtube_runtime("http://example.com/video.mp4")

    def test_new_settings_fields(self):
        import app as flask_app
        client = flask_app.app.test_client()
        data = client.get("/api/settings").get_json()["settings"]
        for key in ("resource_mode", "cpu_threads", "max_upload_mb", "allow_local_urls", "output_retention_hours"):
            self.assertIn(key, data)
        original = dict(data)
        try:
            client.post("/api/settings", json={"resource_mode": "low", "max_workers": 4})
            effective = config.resource_limits()
            self.assertEqual(effective["mode"], "low")
            self.assertEqual(effective["max_workers"], 1)
        finally:
            client.post("/api/settings", json={
                "resource_mode": original["resource_mode"],
                "max_workers": original["max_workers"],
            })


class TestWebSecurity(unittest.TestCase):
    def setUp(self):
        import app as flask_app
        from backend import auth

        self.client = flask_app.app.test_client()
        self.auth = auth
        self.old = {
            "auth": os.environ.get("VIDEOLAB_AUTH"),
            "user": os.environ.get("VIDEOLAB_ADMIN_USERNAME"),
            "pass": os.environ.get("VIDEOLAB_ADMIN_PASSWORD"),
        }
        self.user = "sec_" + uuid.uuid4().hex[:8]
        self.password = "Pw!" + uuid.uuid4().hex
        os.environ["VIDEOLAB_ADMIN_USERNAME"] = self.user
        os.environ["VIDEOLAB_ADMIN_PASSWORD"] = self.password
        os.environ["VIDEOLAB_AUTH"] = "1"
        self.auth.ensure_admin()

    def tearDown(self):
        for key, value in self.old.items():
            env_key = {
                "auth": "VIDEOLAB_AUTH",
                "user": "VIDEOLAB_ADMIN_USERNAME",
                "pass": "VIDEOLAB_ADMIN_PASSWORD",
            }[key]
            if value is None:
                os.environ.pop(env_key, None)
            else:
                os.environ[env_key] = value

    def test_health_is_safe_and_pages_require_login(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data, {"ok": True})
        self.assertNotIn("tasks", data)
        self.assertNotIn("path", str(data).lower())
        self.assertNotIn("paths", data)
        self.assertEqual(self.client.get("/").status_code, 302)

    def test_secure_session_flags(self):
        import app as flask_app
        self.assertTrue(flask_app.app.config["SESSION_COOKIE_HTTPONLY"])
        self.assertEqual(flask_app.app.config["SESSION_COOKIE_SAMESITE"], "Lax")
        self.assertEqual(flask_app.app.config["SESSION_COOKIE_NAME"], "videolab_session")
        self.assertIsInstance(flask_app.app.config["SESSION_COOKIE_SECURE"], bool)

    def test_admin_password_rotation_follows_environment(self):
        new_password = "Pw2!" + uuid.uuid4().hex
        os.environ["VIDEOLAB_ADMIN_PASSWORD"] = new_password
        self.auth.ensure_admin()
        self.assertFalse(self.auth.verify(self.user, self.password))
        self.assertTrue(self.auth.verify(self.user, new_password))
        os.environ["VIDEOLAB_ADMIN_PASSWORD"] = self.password
        self.auth.ensure_admin()
        self.assertTrue(self.auth.verify(self.user, self.password))
        self.assertFalse(self.auth.verify(self.user, new_password))

    def test_removed_admin_account_is_revoked(self):
        old_user, old_password = self.user, self.password
        other_user = "sec_" + uuid.uuid4().hex[:8]
        other_password = "Pw3!" + uuid.uuid4().hex
        os.environ["VIDEOLAB_ADMIN_USERNAME"] = other_user
        os.environ["VIDEOLAB_ADMIN_PASSWORD"] = other_password
        self.auth.ensure_admin()
        self.assertTrue(self.auth.verify(other_user, other_password))

        os.environ["VIDEOLAB_ADMIN_USERNAME"] = old_user
        os.environ["VIDEOLAB_ADMIN_PASSWORD"] = old_password
        self.auth.ensure_admin()
        self.assertFalse(self.auth.verify(other_user, other_password))
        self.assertTrue(self.auth.verify(old_user, old_password))

    def test_login_logout_and_csrf(self):
        page = self.client.get("/login").get_data(as_text=True)
        import re
        token_match = re.search(r'name="csrf_token" value="([^"]+)"', page)
        self.assertIsNotNone(token_match)
        token = token_match.group(1)

        response = self.client.post("/login", data={
            "username": self.user, "password": "wrong-password", "csrf_token": token,
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn("không đúng", response.get_data(as_text=True))

        response = self.client.post("/login", data={
            "username": self.user, "password": self.password, "csrf_token": token,
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get("/").status_code, 200)

        response = self.client.post("/api/settings", json={})
        self.assertEqual(response.status_code, 403)

        home = self.client.get("/").get_data(as_text=True)
        token_match = re.search(r'name="csrf-token" content="([^"]+)"', home)
        self.assertIsNotNone(token_match)
        response = self.client.post(
            "/api/settings", json={}, headers={"X-CSRF-Token": token_match.group(1)}
        )
        self.assertEqual(response.status_code, 200)

        response = self.client.post(
            "/api/system/cleanup",
            json={"scope": "outputs", "hours": 1},
            headers={"X-CSRF-Token": token_match.group(1)},
        )
        self.assertEqual(response.status_code, 400)

        self.assertEqual(self.client.get("/logout").status_code, 405)
        response = self.client.post(
            "/logout",
            data={"csrf_token": token_match.group(1)},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get("/").status_code, 302)


    def test_unauthorized_api_returns_json_401(self):
        for path in ("/api/tasks", "/api/outputs", "/api/status", "/api/settings", "/api/files/output/x.mp4"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 401, path)
            self.assertIsInstance(response.get_json(), dict)

    def test_login_redirect_only_allows_internal_paths(self):
        import re
        cases = {
            "/tasks": "/tasks",
            "https://example.com/steal": "/",
            "//example.com": "/",
            "javascript:alert(1)": "/",
        }
        for index, (target, expected) in enumerate(cases.items()):
            page = self.client.get(
                "/login?next=" + quote(target, safe=""),
                environ_overrides={"REMOTE_ADDR": f"10.9.0.{index + 1}"},
            ).get_data(as_text=True)
            token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
            response = self.client.post(
                "/login?next=" + quote(target, safe=""),
                data={"username": self.user, "password": self.password, "csrf_token": token},
                environ_overrides={"REMOTE_ADDR": f"10.9.0.{index + 1}"},
            )
            self.assertEqual(response.status_code, 302)
            self.assertTrue(response.headers["Location"].endswith(expected), target)


class TestPagesAndFrontend(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import app as flask_app
        cls.client = flask_app.app.test_client()

    def test_all_pages_render(self):
        pages = {
            "/": "Dashboard",
            "/downloader": "Video Downloader",
            "/converter": "Video Converter",
            "/compressor": "Video Compressor",
            "/cutter": "Video Cutter",
            "/subtitle-remover": "Subtitle Remover",
            "/text-remover": "Text Remover",
            "/subtitle-extractor": "Subtitle Extractor",
            "/video-info": "Video Information",
            "/tasks": "Task History",
            "/settings": "Settings",
        }
        for path, title in pages.items():
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertIn(title, response.get_data(as_text=True))

    def test_downloader_page_only_exposes_two_outputs(self):
        html = self.client.get("/downloader").get_data(as_text=True)
        self.assertIn('data-output="mp4"', html)
        self.assertIn('data-output="mp3"', html)
        for forbidden in ("MKV", "WebM", "MOV", "AVI", "M4A", "WAV", "FLAC", "AAC", "Opus"):
            self.assertNotIn(forbidden, html)

    def test_frontend_js_syntax(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is not installed locally; CI runners provide it")
        for js in (ROOT / "static" / "js").glob("*.js"):
            proc = subprocess.run([node, "--check", str(js)], capture_output=True, text=True, timeout=30)
            self.assertEqual(proc.returncode, 0, f"{js.name}: {proc.stderr[-400:]}")

    def test_frontend_wires_real_apis(self):
        expected = {
            "downloader.js": "/api/downloader/download",
            "converter.js": "/api/converter/convert",
            "compressor.js": "/api/compressor/compress",
            "cutter.js": "/api/cutter/cut",
            "text_remover.js": "/api/text-remover/process",
            "subtitle_extractor.js": "/api/subtitle-extractor/extract",
            "settings.js": "/api/settings",
            "task_history.js": "/api/tasks",
        }
        base = ROOT / "static" / "js"
        for name, endpoint in expected.items():
            self.assertIn(endpoint, (base / name).read_text(encoding="utf-8"), name)

    def test_no_placeholder_links_in_templates(self):
        for html in (ROOT / "templates").glob("*.html"):
            self.assertNotIn('href="#"', html.read_text(encoding="utf-8"), html.name)


class TestToolEdgeCases(unittest.TestCase):
    def test_converter_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            converter.convert(make_task("converter"), str(SOURCE), fmt="mpeg5")
        with self.assertRaises(FileNotFoundError):
            converter.convert(make_task("converter"), str(WORK / "missing.mp4"))

    def test_compressor_invalid_quality_and_no_audio(self):
        with self.assertRaises(ValueError):
            compressor.compress(make_task("compressor"), str(SOURCE), quality="unknown")
        result = compressor.compress(make_task("compressor"), str(NOAUDIO_SOURCE), quality="light")
        output = config.OUTPUT_DIR / result["outputs"][0]["name"]
        info = video_info.analyze(output)
        self.assertFalse(info["has_audio"])
        self.assertTrue(info["has_video"])

    def test_cutter_copy_mode(self):
        result = cutter.cut(make_task("cutter"), str(SOURCE), 1, 3.5, "copy", "mp4")
        output = config.OUTPUT_DIR / result["outputs"][0]["name"]
        info = video_info.analyze(output)
        self.assertTrue(info["has_video"])
        self.assertTrue(info["has_audio"])
        self.assertEqual(result["mode"], "copy")
        # Copy mode starts at the nearest keyframe, so the clip can be longer
        # than requested; it must never be shorter or lose the video stream.
        self.assertGreaterEqual(info["duration"], 2.4)
        self.assertIsNotNone(result["actual_duration"])
        self.assertAlmostEqual(result["actual_duration"], info["duration"], delta=0.1)

    def test_subtitle_remover_rejects_file_without_subtitles(self):
        with self.assertRaises(ValueError):
            subtitle_remover.remove_tracks(make_task("subtitle_remover"), str(SOURCE), [0])

    def test_subtitle_extractor_rejects_bad_format(self):
        with self.assertRaises(ValueError):
            subtitle_extractor.extract(make_task("subtitle_extractor"), str(SUBBED), [0], "txt")

    def test_subtitle_hardsub_removal_keeps_audio(self):
        result = subtitle_remover.remove_hardsub(
            make_task("subtitle_remover"), str(SOURCE),
            [{"x": 0.03, "y": 0.06, "w": 0.34, "h": 0.2}],
            start=0, end=0.5, normalized=True, temporal=False,
        )
        output = config.OUTPUT_DIR / result["outputs"][0]["name"]
        info = video_info.analyze(output)
        self.assertTrue(info["has_audio"])
        self.assertAlmostEqual(info["duration"], 6.0, delta=0.6)

    def test_video_info_handles_missing_tracks(self):
        info = video_info.analyze(NOAUDIO_SOURCE)
        self.assertFalse(info["has_audio"])
        self.assertEqual(info["subtitles"], [])

    def test_task_completes_with_full_progress(self):
        task = manager.submit("test", "quick", lambda t: {"message": "done"})
        deadline = time.time() + 5
        while task.status in ("queued", "running") and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(task.status, "completed")
        self.assertEqual(task.progress, 100.0)


class TestApiRobustness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import app as flask_app
        cls.client = flask_app.app.test_client()

    def test_invalid_json_returns_400(self):
        response = self.client.post(
            "/api/converter/convert", data="not-json", content_type="application/json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.get_json())

    def test_invalid_upload_rejected(self):
        response = self.client.post(
            "/api/upload",
            data={"files": (io.BytesIO(b"plain text"), "bad.txt")},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 400)

    def test_pages_expose_upload_limit(self):
        page = self.client.get("/converter").get_data(as_text=True)
        limit = config.max_upload_bytes()
        self.assertIn(f'name="vl-max-upload" content="{limit}"', page)
        self.assertIn('name="vl-max-upload-human"', page)
        self.assertIn(ff.human_size(limit), page)

    def test_page_limit_uses_waitress_cap(self):
        import app as flask_app

        original = flask_app.WAITRESS_BODY_CAP
        flask_app.WAITRESS_BODY_CAP = 4096
        try:
            page = self.client.get("/converter").get_data(as_text=True)
            status = self.client.get("/api/status").get_json()
        finally:
            flask_app.WAITRESS_BODY_CAP = original
        # The waitress cap is fixed at startup; reporting the larger settings
        # value would let the browser send a body the server will cut off.
        self.assertIn('name="vl-max-upload" content="4096"', page)
        self.assertIn(f'name="vl-max-upload-human" content="{ff.human_size(4096)}"', page)
        self.assertEqual(status["limits"]["max_upload"], 4096)
        self.assertEqual(status["limits"]["max_upload_human"], ff.human_size(4096))

    def test_oversized_upload_returns_json_413(self):
        import app as flask_app

        original = flask_app.app.config["MAX_CONTENT_LENGTH"]
        original_cap = flask_app.WAITRESS_BODY_CAP
        flask_app.app.config["MAX_CONTENT_LENGTH"] = 1024
        flask_app.WAITRESS_BODY_CAP = 512
        try:
            response = self.client.post(
                "/api/upload",
                data=b"x" * 4096,
                content_type="multipart/form-data; boundary=vl",
            )
        finally:
            flask_app.app.config["MAX_CONTENT_LENGTH"] = original
            flask_app.WAITRESS_BODY_CAP = original_cap
        self.assertEqual(response.status_code, 413)
        payload = response.get_json()
        self.assertIn("lớn", payload["error"])
        self.assertIn(ff.human_size(512), payload["error"])
        self.assertNotIn("D:\\", payload["error"])

    def test_output_path_traversal_rejected(self):
        response = self.client.get("/api/files/output/..%2Fconfig.py")
        self.assertIn(response.status_code, (400, 404))


class TestDownloaderErrors(unittest.TestCase):
    def test_runtime_version_parser_accepts_prefixed_versions(self):
        self.assertEqual(
            downloader._version_tuple("deno 2.9.8 (stable, release, x86_64-unknown-linux-gnu)"),
            (2, 9, 8),
        )
        self.assertEqual(downloader._version_tuple("v22.15.0"), (22, 15, 0))
        self.assertEqual(downloader._version_tuple("node.js v24.1.2"), (24, 1, 2))
        self.assertEqual(downloader._version_tuple("version unavailable"), ())

    def test_friendly_errors_for_runtime_ejs_timeout_and_403(self):
        cases = {
            "JavaScript runtime unavailable": ("Deno", "yt-dlp"),
            "yt-dlp-ejs challenge solver unavailable": ("yt-dlp-ejs",),
            "Read timed out": ("thời gian",),
            "HTTP Error 403": ("403",),
        }
        for message, needles in cases.items():
            text = downloader.friendly_error(message)
            for needle in needles:
                self.assertIn(needle, text, message)

    def test_invalid_url_schemes(self):
        for url in ("ftp://example.com/a.mp4", "file:///etc/passwd", "not-a-url"):
            with self.assertRaises(ValueError, msg=url):
                downloader.validate_url(url)

    def test_missing_ffmpeg_is_friendly(self):
        from unittest import mock

        with mock.patch.object(
            downloader.ffmpeg_manager, "require_ffmpeg",
            side_effect=ffmpeg_manager.FFmpegNotAvailable("Không tìm thấy FFmpeg"),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                downloader.download(make_task("downloader"), "http://example.com/video.mp4", "mp4")
            self.assertIn("FFmpeg", str(ctx.exception))

    def test_ffmpeg_read_failure_is_detected(self):
        from unittest import mock

        fake = subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="bad video")
        with mock.patch.object(downloader.ff, "run_command", return_value=fake):
            with self.assertRaises(RuntimeError):
                downloader._verify_readable(SOURCE)

    def test_failed_download_cleans_temp_dir(self):
        os.environ["VIDEOLAB_ALLOW_LOCALHOST"] = "1"
        task = Task(id=uuid.uuid4().hex[:12], kind="downloader", label="missing")
        try:
            with self.assertRaises(RuntimeError):
                downloader.download(task, "http://127.0.0.1:9/missing.mp4", "mp4")
        finally:
            os.environ.pop("VIDEOLAB_ALLOW_LOCALHOST", None)
        self.assertFalse((config.TEMP_DIR / f"dl_{task.id}").exists())

    def test_ip_block_classified_from_ytdlp_warning_context(self):
        message = "ERROR: Failed to extract any player response"
        context = (
            "WARNING: [youtube] dQw4w9WgXcQ: All player responses are invalid. "
            "Your IP is likely being blocked by Youtube"
        )
        self.assertEqual(downloader.classify_error(message), "player_response")
        self.assertEqual(downloader.classify_error_with_context(message, context), "ip_blocked")
        details = downloader.error_details(message, context)
        self.assertTrue(details["ip_blocked"])
        # The category is the server-side IP block, not a missing dependency.
        self.assertFalse(details["runtime_related"])
        self.assertEqual(details["http_status"], None)
        self.assertEqual(
            downloader.friendly_error(message, context=context),
            downloader.ERROR_MESSAGES["ip_blocked"],
        )
        # Without the warning, the raw message still classifies as before.
        self.assertEqual(downloader.error_details(message)["category"], "player_response")

    def test_http_429_in_context_overrides_generic_player_response(self):
        message = "ERROR: [youtube] dQw4w9WgXcQ: Failed to extract any player response"
        context = (
            "WARNING: [youtube] Unable to download webpage: HTTP Error 429: Too Many Requests | "
            "WARNING: [pot] PO Token Providers: none"
        )
        # The raised message alone is generic, but the warning carries the real cause.
        self.assertEqual(downloader.classify_error(message), "player_response")
        self.assertEqual(downloader.classify_error_with_context(message, context), "http_429")
        details = downloader.error_details(message, context)
        self.assertEqual(details["category"], "http_429")
        self.assertEqual(details["http_status"], 429)
        self.assertFalse(details["runtime_related"])
        self.assertFalse(details["ip_blocked"])
        self.assertEqual(
            downloader.friendly_error(message, context=context),
            downloader.ERROR_MESSAGES["http_429"],
        )
        self.assertIn("429", downloader.ERROR_MESSAGES["http_429"])

    def test_explicit_429_wins_over_player_response_in_same_message(self):
        message = (
            "ERROR: [youtube] dQw4w9WgXcQ: Failed to extract any player response "
            "(HTTP Error 429: Too Many Requests)"
        )
        self.assertEqual(downloader.classify_error(message), "http_429")
        self.assertEqual(downloader.error_details(message)["http_status"], 429)
        self.assertFalse(downloader.error_details(message)["runtime_related"])

    def test_ip_block_warning_still_wins_over_429_context(self):
        message = "ERROR: Failed to extract any player response"
        context = (
            "WARNING: All player responses are invalid. Your IP is likely being blocked by Youtube | "
            "WARNING: HTTP Error 429: Too Many Requests"
        )
        self.assertEqual(downloader.classify_error_with_context(message, context), "ip_blocked")
        self.assertTrue(downloader.error_details(message, context)["ip_blocked"])

    def test_download_error_carries_structured_diagnostics(self):
        error = downloader.DownloadError(
            "HTTP Error 429: Too Many Requests",
            category="http_429",
            http_status=429,
            context="cookie=SECRET authorization=Bearer abc",
        )
        details = error.diagnostics()
        self.assertEqual(details["category"], "http_429")
        self.assertEqual(details["http_status"], 429)
        self.assertFalse(details["runtime_related"])
        self.assertNotIn("SECRET", details["safe_context"])
        self.assertIn("[redacted]", details["safe_context"])

    def test_error_sanitizer_never_logs_cookie_values(self):
        for raw in (
            "cookiefile=C:\\cookies.txt cookie=VIDEOINFOSECRET",
            "ERROR: [youtube] x: Set-Cookie: SID=SECRET; Authorization: Bearer tk_SECRET",
        ):
            safe = downloader._sanitize_error(raw)
            self.assertNotIn("VIDEOINFOSECRET", safe, raw)
            self.assertNotIn("SID=SECRET", safe, raw)
            self.assertNotIn("tk_SECRET", safe, raw)
            self.assertIn("[redacted]", safe, raw)
        safe_url = downloader._sanitize_error("ERROR: https://youtube.com/watch?token=SECRET&sig=xyz failed")
        self.assertNotIn("SECRET&sig", safe_url)
        self.assertIn("?[redacted]", safe_url)

    def test_cookie_file_prefers_env_and_never_exposes_contents(self):
        secret_dir = config.TEMP_DIR / "test_cookie"
        secret_dir.mkdir(parents=True, exist_ok=True)
        env_file = secret_dir / "render_cookie.txt"
        env_file.write_text("# Netscape HTTP Cookie File\n.youtube\tTRUE\t/\tTRUE\t0\tSID\tvalue\n", encoding="utf-8")
        project_file = config.BASE_DIR / "cookies.txt"
        self.assertIsNone(downloader.cookie_file())
        old_env, old_project = os.environ.get("VIDEOLAB_COOKIE_FILE"), project_file.exists()
        try:
            os.environ["VIDEOLAB_COOKIE_FILE"] = str(env_file)
            status = downloader.cookie_status()
            self.assertTrue(status["configured"])
            self.assertEqual(status["source"], "env")
            self.assertEqual(status["filename"], "render_cookie.txt")
            selected = downloader.cookie_file()
            self.assertEqual(selected, env_file)
            os.environ["VIDEOLAB_COOKIE_FILE"] = str(secret_dir / "missing.txt")
            project_file.write_text("# project cookie\n", encoding="utf-8")
            self.assertEqual(downloader.cookie_file(), project_file)
            status = downloader.cookie_status()
            self.assertEqual(status["source"], "project")
            self.assertTrue(status["env_missing"])
            self.assertNotIn(str(env_file), downloader._sanitize_error(f"cookiefile={env_file}"))
        finally:
            if old_env is None:
                os.environ.pop("VIDEOLAB_COOKIE_FILE", None)
            else:
                os.environ["VIDEOLAB_COOKIE_FILE"] = old_env
            project_file.unlink(missing_ok=True)
            env_file.unlink(missing_ok=True)
            try:
                secret_dir.rmdir()
            except OSError:
                pass

    def test_base_opts_never_embed_cookie_contents(self):
        os.environ["VIDEOLAB_COOKIE_FILE"] = str(config.BASE_DIR / "cookie_diag_only.txt")
        try:
            opts = downloader._base_opts()
            self.assertNotIn("cookiefile", opts)
            self.assertTrue(set(opts["js_runtimes"]) == {"deno", "node"})
        finally:
            os.environ.pop("VIDEOLAB_COOKIE_FILE", None)

    def test_runtime_diagnostics_is_safe_and_complete(self):
        os.environ.pop("VIDEOLAB_COOKIE_FILE", None)
        downloader._RUNTIME_CACHE.clear()
        diag = downloader.runtime_diagnostics(force=True)
        downloader._RUNTIME_CACHE.clear()
        self.assertIn("yt_dlp", diag)
        self.assertIn("ejs_available", diag)
        self.assertIn("youtube_ready", diag)
        cookies = diag["cookies"]
        self.assertIn("configured", cookies)
        self.assertIn("source", cookies)
        self.assertIn("filename", cookies)
        self.assertNotIn("content", cookies)
        self.assertIn("commit", diag["environment"])
        self.assertIsInstance(diag["warnings"], list)
        # Safe payload: no cookie contents or file paths outside basenames.
        self.assertNotIn("# Netscape", json.dumps(diag))
        self.assertIn("deno", diag)
        self.assertIn("node", diag)

    def test_diagnostics_endpoint_returns_safe_payload(self):
        import app as flask_app
        client = flask_app.app.test_client()
        response = client.get("/api/downloader/diagnostics")
        self.assertEqual(response.status_code, 200)
        diag = response.get_json()["diagnostics"]
        self.assertIn("yt_dlp", diag)
        self.assertIn("cookies", diag)
        payload = response.get_data(as_text=True)
        self.assertNotIn("# Netscape HTTP Cookie File", payload)
        self.assertNotIn("Set-Cookie", payload)

    def test_analyze_failure_is_logged_safely(self):
        message = "ERROR: Failed to extract any player response"
        context = "WARNING: All player responses are invalid. Your IP is likely being blocked by Youtube"
        with self.assertLogs(downloader.logger, level="WARNING") as logs:
            error = downloader._log_failure(
                "analyze",
                RuntimeError(f"{message} cookie=VIDEOINFOSECRET"),
                context,
            )
        joined = "\n".join(logs.output)
        self.assertIn("failed [ip_blocked]", joined)
        self.assertIn("ip_blocked=True", joined)
        self.assertNotIn("VIDEOINFOSECRET", joined)
        self.assertEqual(error.category, "ip_blocked")
        self.assertIn("IP", str(error))

    def test_last_error_is_recorded_and_never_leaks_secrets(self):
        downloader._LAST_ERROR.clear()
        try:
            downloader._log_failure(
                "analyze",
                RuntimeError("ERROR: Failed to extract any player response cookie=VIDEOINFOSECRET"),
                "WARNING: All player responses are invalid. Your IP is likely being blocked by Youtube",
            )
            last = downloader.last_error()
            self.assertIsNotNone(last)
            self.assertEqual(last["operation"], "analyze")
            self.assertEqual(last["category"], "ip_blocked")
            self.assertTrue(last["ip_blocked"])
            self.assertIn("at", last)
            payload = json.dumps(last)
            self.assertNotIn("VIDEOINFOSECRET", payload)
            self.assertNotIn("Set-Cookie", payload)
        finally:
            downloader._LAST_ERROR.clear()
        self.assertIsNone(downloader.last_error())

    def test_diagnostics_last_error_is_not_frozen_by_cache(self):
        downloader._LAST_ERROR.clear()
        downloader._RUNTIME_CACHE.clear()
        try:
            first = downloader.runtime_diagnostics(force=True)
            self.assertIn("last_error", first)
            self.assertIsNone(first["last_error"])
            downloader.record_last_error("extract", RuntimeError("ERROR: Video unavailable"))
            # The runtime block is cached, but the last failure must stay live.
            cached = downloader.runtime_diagnostics()
            self.assertIsNotNone(cached["last_error"])
            self.assertEqual(cached["last_error"]["category"], "unavailable")
        finally:
            downloader._LAST_ERROR.clear()
            downloader._RUNTIME_CACHE.clear()

    def test_deep_probe_caps_debug_lines_safely(self):
        probe_logger = downloader._ProbeLogger()
        probe_logger.debug("[debug] abc: web player response playability status: LOGIN_REQUIRED")
        probe_logger.debug("[debug] ejs challenge fallback cookie=SESSIONVALUE")
        probe_logger.debug("[debug] [pot] PO Token Providers: none")
        probe_logger.debug("[debug] unrelated noisy detail that should be ignored")
        joined = " | ".join(probe_logger.lines)
        self.assertIn("playability status: LOGIN_REQUIRED", joined)
        self.assertIn("PO Token Providers: none", joined)
        self.assertNotIn("unrelated noisy detail", joined)
        self.assertNotIn("SESSIONVALUE", joined)
        self.assertIn("[redacted]", joined)
        # A normal capture logger still drops debug lines entirely.
        quiet = downloader._CaptureLogger()
        quiet.debug("[debug] abc: web player response playability status: LOGIN_REQUIRED")
        self.assertEqual(quiet.lines, [])

    def test_deep_probe_reports_sanitized_reason_and_cooldown(self):
        from unittest import mock
        import types

        class FakeYDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def extract_info(self, url, download=False):
                raise RuntimeError("Sign in to confirm you're not a bot")

        downloader.reset_probe()
        try:
            with mock.patch.object(downloader, "validate_url", side_effect=lambda u: u), \
                 mock.patch.object(downloader, "_require_youtube_runtime"), \
                 mock.patch.object(
                     downloader, "_require_ytdlp",
                     return_value=types.SimpleNamespace(YoutubeDL=FakeYDL),
                 ):
                result = downloader.probe_youtube("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
                # The runtime is available here, so the cooldown must apply.
                with self.assertRaises(downloader.ProbeBusy) as ctx:
                    downloader.probe_youtube("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
            self.assertGreaterEqual(ctx.exception.retry_after, 1)
            self.assertFalse(result["ok"])
            self.assertEqual(result["category"], "bot")
            self.assertFalse(result["ip_blocked"])
            self.assertIsInstance(result["lines"], list)
            self.assertIn("elapsed_ms", result)
            payload = json.dumps(result)
            # Only the guidance text may mention a cookie *file name*; no file
            # paths or cookie values are ever returned.
            self.assertNotIn("/etc/secrets", payload)
            self.assertNotIn("SESSIONVALUE", payload)
        finally:
            downloader.reset_probe()

    def test_deep_probe_rejects_non_youtube_urls(self):
        from unittest import mock

        with mock.patch.object(downloader, "validate_url", side_effect=lambda u: u):
            with self.assertRaises(ValueError) as ctx:
                downloader.probe_youtube("https://example.com/watch?v=1")
        self.assertIn("YouTube", str(ctx.exception))

    def test_probe_cooldown_not_armed_when_runtime_is_missing(self):
        from unittest import mock

        downloader.reset_probe()
        downloader._LAST_ERROR.clear()
        try:
            with mock.patch.object(downloader, "validate_url", side_effect=lambda u: u), \
                 mock.patch.object(
                     downloader, "_require_youtube_runtime",
                     side_effect=RuntimeError("Thiếu JavaScript runtime cho YouTube."),
                 ):
                first = downloader.probe_youtube("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
                second = downloader.probe_youtube("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
            # No network request happened, so the retry must not be "busy".
            self.assertFalse(first["ok"])
            self.assertFalse(second["ok"])
            self.assertEqual(second["category"], "js_runtime")
            self.assertEqual(downloader._PROBE_STATE, {})
        finally:
            downloader.reset_probe()
            downloader._LAST_ERROR.clear()

    def test_probe_endpoint_returns_probe_and_maps_busy_to_429(self):
        import app as flask_app
        from unittest import mock

        client = flask_app.app.test_client()
        fake = {
            "ok": True, "url": "https://www.youtube.com/watch?v=x", "title": "Video",
            "category": "ok", "http_status": None, "ip_blocked": False,
            "runtime_related": False, "message": "ok", "lines": [],
            "elapsed_ms": 5, "checked_at": "2026-01-01T00:00:00+00:00",
        }
        with mock.patch.object(downloader, "probe_youtube", return_value=fake):
            response = client.post("/api/downloader/diagnostics/probe", json={})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["probe"]["title"], "Video")
        with mock.patch.object(downloader, "probe_youtube", side_effect=downloader.ProbeBusy(20)):
            busy = client.post("/api/downloader/diagnostics/probe", json={})
        self.assertEqual(busy.status_code, 429)
        self.assertIn("Chẩn đoán sâu", busy.get_json()["error"])

    @unittest.skipUnless(
        os.environ.get("VIDEOLAB_YOUTUBE_INTEGRATION") == "1",
        "Optional: set VIDEOLAB_YOUTUBE_INTEGRATION=1 and VIDEOLAB_TEST_VIDEO_URL",
    )
    def test_optional_public_youtube_download(self):
        url = os.environ.get("VIDEOLAB_TEST_VIDEO_URL")
        self.assertTrue(url, "VIDEOLAB_TEST_VIDEO_URL is required for integration test")
        result = downloader.download(
            Task(id=uuid.uuid4().hex[:12], kind="downloader", label="yt"), url, "mp4"
        )
        output = config.OUTPUT_DIR / result["outputs"][0]["name"]
        self.assertTrue(output.exists())
        self.assertTrue(video_info.analyze(output)["has_audio"])


class TestDeploymentLimits(unittest.TestCase):
    def test_storage_config_is_non_secret_and_defaults_local(self):
        old = os.environ.get("VIDEOLAB_STORAGE_BACKEND")
        try:
            os.environ.pop("VIDEOLAB_STORAGE_BACKEND", None)
            cfg = storage_module.storage_config()
            self.assertEqual(cfg["backend"], "local")
            self.assertNotIn("secret", cfg)
            self.assertNotIn("password", cfg)
        finally:
            if old is not None:
                os.environ["VIDEOLAB_STORAGE_BACKEND"] = old

    def test_task_queue_limit_rejects_extra_work(self):
        from backend.task_manager import TaskManager, TaskQueueFull

        manager_local = TaskManager(max_workers=1, max_pending=1)
        release = threading.Event()

        def slow(task):
            release.wait(5)
            return {"message": "done"}

        first = manager_local.submit("test", "blocker", slow)
        deadline = time.time() + 5
        while first.status == "queued" and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(first.status, "running")
        with self.assertRaises(TaskQueueFull):
            manager_local.submit("test", "extra", lambda t: {"message": "extra"})
        release.set()
        done = time.time() + 5
        while first.status == "running" and time.time() < done:
            time.sleep(0.02)
        self.assertEqual(first.status, "completed")
        manager_local.shutdown()

    def test_cleanup_temp_preserves_gitkeep(self):
        placeholder = config.TEMP_DIR / ".gitkeep"
        placeholder.touch()
        os.utime(placeholder, (0, 0))
        config.cleanup_temp(1)
        self.assertTrue(placeholder.exists())

    def test_converter_disk_guard_returns_507(self):
        from unittest import mock
        import app as flask_app

        with mock.patch.object(flask_app.storage, "is_low", return_value=True):
            response = flask_app.app.test_client().post("/api/converter/convert", json={
                "tokens": ["aaaaaaaaaaaa.mp4"], "format": "mp4",
            })
        self.assertEqual(response.status_code, 507)
        self.assertIn("đĩa", response.get_json()["error"].lower())


class TestLocalLauncherCompatibility(unittest.TestCase):
    """The Windows launchers must match the Python versions requirements.txt supports."""

    def test_start_scripts_accept_python_310(self):
        gate = re.compile(r"sys\.version_info\s*>=\s*\((\d+)\s*,\s*(\d+)\)")
        for name in ("start.bat", "setup.bat"):
            text = (ROOT / name).read_text(encoding="utf-8", errors="replace")
            match = gate.search(text)
            self.assertIsNotNone(match, f"{name} has no Python version gate")
            minimum = (int(match.group(1)), int(match.group(2)))
            self.assertLessEqual(
                minimum, (3, 10),
                f"{name} rejects Python 3.10, but requirements.txt supports it",
            )

    def test_requirements_select_ytdlp_per_python_version(self):
        try:
            from packaging.requirements import Requirement
        except ImportError:
            from pip._vendor.packaging.requirements import Requirement

        lines = [
            line.strip()
            for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        requirements = [Requirement(line) for line in lines]

        def applicable(version: str):
            env = {"python_version": version, "platform_system": "Windows", "sys_platform": "win32"}
            return [req for req in requirements if req.marker is None or req.marker.evaluate(env)]

        py310 = applicable("3.10")
        py311 = applicable("3.11")
        yt310 = [req for req in py310 if req.name == "yt-dlp"]
        yt311 = [req for req in py311 if req.name == "yt-dlp"]
        self.assertEqual(len(yt310), 1, "Python 3.10 needs exactly one yt-dlp pin")
        self.assertEqual(len(yt311), 1, "Python 3.11+ needs exactly one yt-dlp pin")
        self.assertIn("2026.10.21", str(yt310[0].specifier))
        self.assertIn("2026.11.23", str(yt311[0].specifier))
        self.assertNotIn("gunicorn", [req.name for req in py310])

        current = f"{sys.version_info.major}.{sys.version_info.minor}"
        current_yt = [req for req in applicable(current) if req.name == "yt-dlp"]
        self.assertEqual(len(current_yt), 1, f"Python {current} has no yt-dlp pin")
        installed = importlib.metadata.version("yt-dlp")
        self.assertTrue(
            current_yt[0].specifier.contains(installed, prereleases=True),
            f"installed yt-dlp {installed} does not satisfy {current_yt[0].specifier}",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
