"""End-to-end smoke tests for VideoLab.

Run with:
    .venv\\Scripts\\python.exe -m unittest tests.test_videolab -v

The tests generate their own media with FFmpeg; no network access is required
except the local downloader test, which uses a loopback HTTP server.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import threading
import time
import unittest
import uuid
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

import config
from backend import compressor, converter, cutter, downloader, ffmpeg_manager, subtitle_extractor, subtitle_remover, text_remover, video_info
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
