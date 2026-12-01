# VideoLab Release Audit Report

- Branch: `fix/videolab-render-reliability`
- Base commit: `232f8c7`
- Scope: final review after the YouTube/runtime, downloader, test-suite and Render-readiness work.
- Deployment status: **not deployed to Render**.

## 1. Files changed

Modified:

`.github/workflows/ci.yml`, `DEPLOYMENT.md`, `Dockerfile`, `KNOWN_LIMITATIONS.md`, `README.md`, `README.vi.md`, `RENDER_DEPLOYMENT_GUIDE.md`, `TEST_REPORT.md`, `app.py`, `backend/downloader.py`, `backend/storage.py`, `backend/task_manager.py`, `config.py`, `render.yaml`, `requirements.txt`, `setup.bat`, `static/js/downloader.js`, `templates/downloader.html`, `tests/test_videolab.py`.

Added: `RELEASE_AUDIT_REPORT.md`.

## 2. Features completed or hardened

- **Downloader**: MP4/MP3 only, structured Vietnamese error classification, YouTube runtime/EJS guard, friendly player-response guidance, analysis cache, cancel/retry UI, disk checks, controlled temp cleanup, FFprobe output verification.
- **FFmpeg/yt-dlp environment**: Python 3.11 image, `yt-dlp[default]>=2026.11.23,<2027`, `yt-dlp-ejs`, Deno 2.9.8 with verified SHA-256, FFmpeg/FFprobe from apt.
- **Task management**: single in-process worker, `VIDEOLAB_MAX_PENDING_TASKS=10` with HTTP 429, resource mode caps, FFmpeg thread limiting, task persistence contract for a future Redis/database backend.
- **Storage**: local adapter, free-space checks before upload/tasks/download, configurable retention, optional non-secret object-storage configuration.
- **Security/auth**: single-admin login from environment, PBKDF2 hashes, secure sessions, CSRF, rate limiting, SSRF guard, path-traversal protection, safe error responses.
- **Docs**: English and Vietnamese documentation now distinguish local processing from hosted processing and state Render Free limitations.

## 3. Bugs fixed during the release cycle

- `js_runtimes` was incorrectly passed as a list; yt-dlp expects a dict. Fixed to `{"deno": {}, "node": {}}`.
- A Windows-only test path broke CI on Ubuntu; replaced with a temporary platform-independent fake executable.
- Generic error handler converted `405` into `500`; `HTTPException` is now returned unchanged.
- Friendly JS-runtime error did not mention `yt-dlp[default]`; corrected.
- Error classification could match “requested format” as “video unavailable”; reordered patterns.
- Local documentation still described VideoLab as local-only; updated for hosted mode.
- CI found the Deno zip extracts the binary at archive root (`deno`), not in a nested platform folder. Fixed both `Dockerfile` and CI install paths; checksum verification remains unchanged.
- `cleanup_temp()` deleted the tracked `temp/.gitkeep` placeholder during startup cleanup. It now skips `.gitkeep`; regression test added.

## 4. Test results

| Group | Result |
|---|---|
| `python -m compileall -q app.py config.py backend tests` | PASS |
| `python -m unittest tests.test_videolab` | **Ran 62 tests — OK (skipped=2)** |
| Executed/passed | **60** |
| Failed | **0** |
| Skipped | 2 — local Node.js syntax check and optional real YouTube integration |
| `python -m pip check` | PASS — no broken requirements |
| Requirements dry-run | Resolves `yt-dlp 2026.11.23` and `yt-dlp-ejs 0.8.0` |
| Secret scan | 0 hits |
| Forbidden tracked files | Only `.gitkeep` placeholders in runtime directories |
| Windows paths in Dockerfile | None |

The `ERROR: [generic] missing ... WinError 10061` line in test output is emitted by an intentional failure test; the suite result is still OK.

## 5. Docker and CI status

- Dockerfile statically reviewed: Python 3.11, FFmpeg/FFprobe, Deno with checksum verification, `yt-dlp[default]`, Gunicorn one worker, `PORT` binding, `/health` healthcheck.
- Docker build/startup, in-container FFmpeg/FFprobe/Deno checks: **NOT TESTED locally** because Docker is unavailable in this environment.
- GitHub Actions workflow was updated with Python 3.11, FFmpeg, verified Deno, `pip check`, full tests, Docker build/run, health check and in-container tool checks; CI result is **NOT TESTED** until the branch is pushed.

## 6. Remaining limitations

- Render Free filesystem is ephemeral; uploads/outputs may be lost on restart or redeploy.
- Task state is in memory; one Gunicorn worker and one video task at a time.
- Cloud caps: 100 MB upload, 10 pending tasks.
- Single-admin authentication only; no multi-user tenancy or public registration.
- Real YouTube download was not exercised against a public video; environment prerequisites are installed/checked but platform-side blocks may still occur.
- Text Remover and burned-in Subtitle Remover are best-effort inpainting, not perfect restoration; no OCR and no large AI model.
- No open-source license has been chosen.

## 7. Owner steps for Render

1. Review the diff and commit on this branch.
2. Push the branch to trigger GitHub Actions; confirm the Docker CI run passes.
3. Merge to `main` only after CI is green.
4. Create a Render Web Service from `hdt126/VideoLab` using `render.yaml` (free plan).
5. Fill `VIDEOLAB_ADMIN_USERNAME` and `VIDEOLAB_ADMIN_PASSWORD` in the Render Dashboard.
6. Verify the HTTPS URL, `/health`, login, a small MP4 conversion and an MP3 download.
7. Add persistent/object storage before relying on long-term file retention.
