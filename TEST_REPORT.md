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

Previous release CI result: **PASS** — workflow `46436566353` (commit `45e0d4d`) completed successfully:

- Python 3.10, apt FFmpeg, dependencies, syntax check: PASS
- Full unittest suite on Ubuntu: PASS
- Docker image build: PASS
- Docker container startup on port 10000: PASS
- `/health` readiness: PASS
- `ffmpeg -version` and `ffprobe -version` inside container: PASS
- Container cleanup: PASS

That result applies to the previous release commit. The new yt-dlp/Deno/Docker changes on `fix/videolab-render-reliability` have **not been pushed**, so their CI result is **NOT TESTED** yet. The only annotation in the previous run was a non-blocking deprecation notice for `actions/checkout@v4` / `actions/setup-python@v5` under Node 24.

## Expanded suite (Prompt 4)

- `python -m compileall -q app.py config.py backend tests` → exit 0.
- `python -m unittest tests.test_videolab` → **Ran 63 tests — OK (skipped=2)**.
  - Executed/passed: **61**. Failed: **0**. Skipped: **2**.
  - Skipped: local Node.js syntax check (Node unavailable locally; CI runners have it) and optional real YouTube integration (requires `VIDEOLAB_YOUTUBE_INTEGRATION=1` + `VIDEOLAB_TEST_VIDEO_URL`).
- New coverage: all 11 pages, frontend API wiring/no placeholder links, converter/compressor/cutter/subtitle/text edge cases, subtitle hardsub audio preservation, task completion progress, API invalid JSON/upload/path traversal, downloader error categories/runtime guards/mocks/temp cleanup.
- One real code issue found and fixed: `js_runtime` friendly error did not mention `yt-dlp[default]`; the test now passes with the corrected message.

## Deployment limits (Prompt 5)

| Check | Result |
|---|---|
| Compileall after deployment changes | PASS |
| Full unittest | **Ran 62 tests — OK (skipped=2)** |
| Task queue cap | PASS — 1 pending task limit rejects extra submit with `TaskQueueFull` |
| Disk guard in converter API | PASS — mocked low disk returns HTTP 507 |
| Storage config | PASS — defaults to `local`, reads no secret fields |
| Docker build / Render live | **NOT TESTED locally** — Docker unavailable; CI updated with verified Deno install and branch triggers |

## Not tested

- Real external video sites, DRM, paywall, live streams.
- Long video / high concurrency stress.
- Persistent or object storage integration.
- Live Render deployment and HTTPS URL.

## yt-dlp / Deno environment checks (this branch)

| Check | Result |
|---|---|
| `compileall -q app.py config.py backend tests` | PASS |
| Local unittest suite | **Ran 35 tests — OK** (includes YouTube friendly-error and runtime-guard test) |
| `yt-dlp --version` (local venv) | `2026.10.21` — older than the new required stable baseline |
| `yt-dlp-ejs` (local venv) | Not installed — expected; local Python is 3.10 and requirements now need 3.11+ |
| `pip install --dry-run --ignore-requires-python -r requirements.txt` | Resolved cleanly: `yt-dlp 2026.11.23`, `yt-dlp-ejs 0.8.0` |
| `js_runtimes` API format | Verified as `{'deno': {}, 'node': {}}` with installed yt-dlp |
| `deno` on local Windows | Not installed — Downloader now shows an actionable warning for YouTube |
| Docker build / Deno in container | **NOT TESTED locally** (Docker unavailable); CI updated to verify `deno --version`, `yt-dlp --version`, and `yt-dlp-ejs` import in container |

## YouTube diagnostics branch (`fix/videolab-youtube-diagnostics`)

| Check | Result |
|---|---|
| `compileall -q app.py backend config.py tests` | PASS |
| Full unittest suite | **Ran 72 tests — OK (skipped=2)** |
| New diagnostics tests | PASS — IP-block context, structured `DownloadError`, cookie env precedence, sanitizer, diagnostics endpoint, safe logging |
| `pip check` | PASS — no broken requirements |
| Local `/health` | PASS — exactly `{"ok":true}` |
| `GET /api/downloader/diagnostics` | PASS — reports Python/yt-dlp/EJS/Deno/Node, cookie presence, commit flag; no cookie contents |
| Preview YouTube analyze (real public video) | PASS — title and heights returned with temp Deno `2.9.8` + `yt-dlp-ejs 0.8.0` |
| Preview YouTube MP4 download (real public video) | PASS — 506,018-byte 144p MP4, h264 video probed |
| Settings → Chẩn đoán YouTube | PASS — settings.js syntax checked with Deno; page renders diagnostics card |
| Render YouTube result | **NOT VERIFIED** — no Render dashboard/logs/deployed commit available. The branch adds diagnostics and an honest `ip_blocked` category; it does not claim a Render fix without a live test |

## Last-error diagnostics follow-up (`fix/videolab-last-error-diagnostics`)

Triggered by the live Render result: commit `cbec181`, `youtube_ready: true`,
Deno `2.9.8` executing, `yt-dlp-ejs 0.8.0`, but a real analyze still returned
`Failed to extract any player response`.

| Check | Result |
|---|---|
| Full unittest suite | **Ran 79 tests - OK (skipped=2)** |
| New tests | PASS — last-error recording/sanitizing, cache-independent `last_error`, probe debug filtering, probe cooldown → HTTP 429, probe endpoint payload, non-YouTube probe rejected, missing runtime does not arm cooldown |
| `POST /api/downloader/diagnostics/probe` | PASS — returns `ok/category/lines/elapsed_ms`, sanitized; busy requests return 429; a missing runtime returns `js_runtime` twice (cooldown not armed); non-YouTube URL returns 400 |
| Node badge | PASS — shows **Không bắt buộc** when Deno is the working runtime (Node is a fallback only) |
| `settings.js` syntax (Deno `check`) | PASS |
| `player_response` message length | 196 chars (limit 220 in tests); no longer blames missing packages |
| Render result | **Still FAIL on YouTube extraction** — runtime is proven ready, so the cause is YouTube-side IP refusal; **Lỗi gần nhất** + **Chẩn đoán sâu** now expose the sub-reason. No server-side fix is claimed |

## HTTP 429 follow-up (`fix/videolab-429-classification`)

Triggered by the Render download after `6cf9c61`: the failure showed **HTTP 429
Too Many Requests** together with `[pot] PO Token Providers: none`, but the old
classifier could still label the generic `Failed to extract any player
response` text as `player_response`.

| Check | Result |
|---|---|
| Full unittest suite | **Ran 82 tests - OK (skipped=2)** |
| New tests | PASS — 429 in warning context overrides generic `player_response`; explicit 429 in the same message wins; an explicit IP-block warning still wins over 429; the probe captures the `PO Token Providers: none` line |
| 429 message | PASS — explains hosting-IP rate limiting, the retry window, and that `PO Token Providers: none` is informational |
| Render result | **HTTP 429 observed** — YouTube rate-limits the Render egress IP. This is external; the app now reports it accurately instead of blaming a missing runtime |

