# Test Report — VideoLab Final Release

## Environment

| Item | Result |
|---|---|
| Python | 3.10.9 (`.venv`) |
| FFmpeg / FFprobe | 9.1 essentials, local Windows binaries |
| Docker | **NOT AVAILABLE** locally — `docker --version` command not found |
| Git | 2.56.1 |
| GitHub CLI | 2.106.0, authenticated as `hdt126` |

## Automated tests

```bat
.venv\Scripts\python.exe -m compileall -q app.py config.py backend tests
.venv\Scripts\python.exe -m unittest tests.test_videolab -v
```

- `compileall` → **PASS** (exit 0).
- `unittest` → **Ran 34 tests — OK**.

### Coverage summary

| Area | Tests | Result |
|---|---|---|
| Existing video tools (convert/compress/cut/subtitles/text/API/task) | 27 | PASS |
| Downloader MP4 / MP3 / no-audio / invalid type / quality suggestion | included above | PASS |
| FFmpeg manager discovery, env override, capabilities | included above | PASS |
| Cloud resource caps (`VIDEOLAB_MAX_WORKERS`, `VIDEOLAB_MAX_UPLOAD_MB`) | `test_cloud_resource_limits` | PASS — 1 worker, 100 MB cap, TaskManager honours limit |
| Health minimal response | `test_health_is_safe_and_pages_require_login` | PASS — exactly `{"ok": true}` |
| Unauthorized API JSON 401 | `test_unauthorized_api_returns_json_401` | PASS for tasks/outputs/status/settings/file |
| CSRF + POST logout | `test_login_logout_and_csrf` | PASS — missing CSRF → 403, GET logout → 405, POST logout clears session |
| Login redirect safety | `test_login_redirect_only_allows_internal_paths` | PASS — internal path kept; `https://`, `//host`, `javascript:` rejected |
| Secure session flags | `test_secure_session_flags` | PASS |
| Output retention setting / confirm requirement | included in settings + security tests | PASS |

During testing a real bug was found and fixed: the generic exception handler converted `405 Method Not Allowed` into `500`; now `HTTPException` is returned unchanged.

## Browser smoke test

| Check | Result |
|---|---|
| `/health` | `{"ok":true}` |
| Unauthenticated `/` | Redirect to `/login` |
| Unauthenticated API calls | 401 JSON (server log confirmed) |
| Login/logout flow with CSRF | PASS |
| 0 browser console errors | PASS |

## Docker / CI

Local Docker is unavailable, so build/run, port binding, Gunicorn startup and in-container FFmpeg checks are **NOT TESTED locally**.

`.github/workflows/ci.yml` was added to perform these checks on every push/PR to `main`:

1. Ubuntu runner, Python 3.10, apt FFmpeg.
2. Install dependencies, syntax check, full unittest.
3. Build Docker image.
4. Run container on port 10000 with dummy env values.
5. Poll `/health`.
6. Run `ffmpeg -version` and `ffprobe -version` inside the container.
7. Cleanup container.

The first CI run (`46435739247`) failed only because `test_ffmpeg_path_env_override` used a Windows-only path on Ubuntu. The test was made platform-independent and CI was re-run.

**Final CI result: PASS** — workflow `46436566353` (commit `45e0d4d`) completed successfully:

- Python 3.10, apt FFmpeg, dependencies, syntax check: PASS
- Full unittest suite on Ubuntu: PASS
- Docker image build: PASS
- Docker container startup on port 10000: PASS
- `/health` readiness: PASS
- `ffmpeg -version` and `ffprobe -version` inside container: PASS
- Container cleanup: PASS

Docker CI is therefore marked **PASS** based on the actual workflow run, not a local assumption. The only annotation is a non-blocking deprecation notice for `actions/checkout@v4` / `actions/setup-python@v5` running under Node 24.

## Not tested

- Real external video sites, DRM, paywall, live streams.
- Long video / high concurrency stress.
- Persistent or object storage integration.
- Live Render deployment and HTTPS URL.
