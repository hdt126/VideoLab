# Known Limitations — Current Release

## Deployment

1. **Docker was not testable locally** (Docker is not installed), but GitHub Actions CI `46436566353` successfully built the image, started the container, checked `/health`, and verified `ffmpeg`/`ffprobe` inside the container. Local Docker checks remain `NOT TESTED`; CI Docker checks are **PASS**.
2. **Render is deployed by the owner.** The service runs commit `cbec181` (merge of PR #3) with the Docker image, `render.yaml` values and HTTPS. VideoLab does not deploy or inspect the owner's Render account automatically.
3. **Ephemeral filesystem.** Render Free storage is temporary. Uploads, outputs and logs may be lost when the service restarts or redeploys. VideoLab is not claiming permanent storage.
4. **Object storage not integrated.** `backend/storage.py` is a local adapter with a clear extension point; S3-compatible storage is not implemented and no external service was registered.
5. **In-memory task state.** Task progress and cancellation live in one Gunicorn worker. A restart cancels active jobs. `backend/task_store.py` defines the contract for a future Redis/database store, but no shared store is active.

## Security / access control

6. **Single administrator only.** There is no public registration, password reset, role management or per-user file ownership. This is intentional for the current release.
7. **In-process rate limiting.** The limiter is per worker; it is adequate only while running one Gunicorn worker.
8. **Secure cookies require HTTPS.** `VIDEOLAB_COOKIE_SECURE=1` is set for Render; local desktop mode sets it to `0` so HTTP works.
9. **No third-party penetration test** was performed. Gitleaks was not installed; a manual secret scan was used.
10. **Cloud caps are hard limits.** `VIDEOLAB_MAX_WORKERS=1`, `VIDEOLAB_MAX_UPLOAD_MB=100` and `VIDEOLAB_MAX_PENDING_TASKS=10` cannot be raised through Settings on Render Free. Extra queued jobs receive HTTP 429. Native NumPy/OpenCV threads are capped to 1 in the image. This is intentional but limits large/concurrent files.
11. **Login redirects are internal-only.** External `next` URLs are rejected; this may surprise users who bookmark deep links with external hosts.
12. **YouTube was tested on a residential/preview network only.** With yt-dlp stable `2026.11.23`, `yt-dlp[default]`, `yt-dlp-ejs 0.8.0` and Deno `2.9.8`, a real public video analyzed and downloaded (144p H.264 MP4). YouTube can still block datacenter IPs or require cookies/PO tokens; that case is reported with a clear message instead of a crash.
13. **The Render `player response` failure is not confirmed fixed.** The owner's Render service runs `cbec181` and diagnostics are green (`youtube_ready: true`, Deno `2.9.8`, `yt-dlp-ejs 0.8.0`), yet a real analyze still fails with `Failed to extract any player response`. Because the runtime is proven ready, this points to YouTube refusing the Render egress IP, not a missing package; the exact sub-reason can only be read from the app's own diagnostics. The new **Lỗi gần nhất** and **Chẩn đoán sâu** entries expose that reason and remain the evidence source. Datacenter IP blocking is an external limitation and is not bypassed.
14. **Cookie support is optional and manual.** `VIDEOLAB_COOKIE_FILE` can point to a Render Secret File, but VideoLab never logs cookie contents, never bundles cookies into the image, and does not bypass DRM, paywalls or access controls.
12. **Logout requires POST + CSRF.** A plain GET to `/logout` returns 405 by design.

## FFmpeg / processing

10. **Container FFmpeg build differs.** Debian FFmpeg may expose a different encoder set than the local gyan.dev build. Runtime capability checks exist, but container encoding was not executed.
11. **Inpainting is best-effort.** Complex backgrounds may leave artifacts; no AI model is downloaded or used.
12. **Bitmap subtitles** are not OCR'd. They can be removed, not converted to text formats.
13. **Downloader scope** remains public/permitted sources only: MP4 and MP3 outputs; no DRM, paywall, live or private content.

## Licensing

14. No `LICENSE` file has been added because no license decision was provided by the owner. FFmpeg Essentials from gyan.dev is GPL; review obligations before redistribution.
