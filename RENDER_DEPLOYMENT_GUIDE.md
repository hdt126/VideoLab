# Render Deployment Guide — VideoLab

This guide deploys the repository at `https://github.com/hdt126/VideoLab` to a Render **Docker Web Service**. The configuration uses the free plan; no paid service is required or enabled automatically.

## 1. Prerequisites

- A Render account.
- The GitHub repository connected to your Render account.
- Permission to create a Web Service.

## 2. Create the service

1. In Render Dashboard: **New + → Web Service**.
2. Connect GitHub and select **hdt126 / VideoLab**.
3. Runtime: **Docker**.
4. Dockerfile path: `./Dockerfile`.
5. Plan: choose the **Free** plan (or any plan you prefer). VideoLab does not require a paid add-on.
6. Health Check Path: `/health`.
7. Set **Auto Deploy** if you want pushes to `main` to redeploy.

Alternatively, Render can read `render.yaml` from the repository. The file is already set to `env: docker`, `plan: free`, `healthCheckPath: /health`, and does not contain secrets.

## 3. Environment variables

Set these in the Render Dashboard. **Do not paste them into source code or chat.**

| Key | Example / instruction |
|---|---|
| `VIDEOLAB_SECRET_KEY` | Let Render generate it, or use a long random string |
| `VIDEOLAB_AUTH` | `1` |
| `VIDEOLAB_COOKIE_SECURE` | `1` — requires HTTPS; set `0` only for local HTTP testing |
| `VIDEOLAB_ADMIN_USERNAME` | Your admin username |
| `VIDEOLAB_ADMIN_PASSWORD` | A strong password |
| `VIDEOLAB_ALLOW_LOCALHOST` | `0` |
| `VIDEOLAB_CLOUD` | `1` — shows the ephemeral-storage warning |
| `VIDEOLAB_MAX_WORKERS` | `1` — one video task at a time |
| `VIDEOLAB_MAX_UPLOAD_MB` | `100` — hard upload cap on Free |
| `VIDEOLAB_MAX_PENDING_TASKS` | `10` — cap the combined queued/running task count; reject extra submissions with HTTP 429 |
| `VIDEOLAB_DEBUG` | `0` |
| `VIDEOLAB_COOKIE_FILE` | Optional: a Render Secret File path such as `/etc/secrets/cookies.txt`. Never commit cookie contents. Leave unset to use no cookies |
| `VIDEOLAB_HOST` | `0.0.0.0` |
| `VIDEOLAB_NO_BROWSER` | `1` |
| `FFMPEG_PATH` | `/usr/bin/ffmpeg` |
| `FFPROBE_PATH` | `/usr/bin/ffprobe` |

Render injects `PORT` automatically. The container defaults to `10000` only when `PORT` is absent.

## 4. First deploy

1. Click **Create Web Service**.
2. Wait for the build to finish.
3. Open the Render-provided URL (HTTPS).
4. Confirm `/health` returns HTTP 200 with exactly `{"ok":true}` — no task data, paths or dependency details.
5. Open `/login` and sign in with the admin credentials.

## 5. Verify inside the container

If you use Render Shell (or local Docker), run:

```bash
ffmpeg -version
ffprobe -version
python -c "import cv2; print(cv2.__version__)"
```

These must succeed. VideoLab also logs FFmpeg/FFprobe versions at startup.

### YouTube diagnostics on Render

After signing in, open **Settings → Chẩn đoán YouTube** or `GET /api/downloader/diagnostics`. The response only contains versions, runtime/execute flags, cookie configured/source/filename, and safe environment flags — never cookie contents or secrets.

A `player_response` failure with `youtube_ready: true` means the code and dependencies are present but YouTube rejected the server IP. That is a hosting-side limitation. VideoLab does not use proxies, IP rotation, CAPTCHA evasion or account-cookie scraping; use another network or a legitimate cookie file supplied as a Render Secret File and referenced by `VIDEOLAB_COOKIE_FILE`.

## 6. Persistent storage

Render's default filesystem is ephemeral. Uploads, outputs and logs are **not guaranteed after a restart or redeploy**.

- For evaluation: the current local adapter is sufficient.
- Cloud caps from `VIDEOLAB_MAX_WORKERS` and `VIDEOLAB_MAX_UPLOAD_MB` override higher values in Settings; a banner warns users on every page.
- Temporary files are cleaned using the `cleanup_hours` setting.
- Output files are **never deleted automatically**. Set `output_retention_hours` in Settings and use **Xóa output cũ** with explicit confirmation when you want to remove old results.
- For production: attach a persistent disk or implement object storage in `backend/storage.py`.
- `storage_config()` reads only optional, non-secret variables (`VIDEOLAB_STORAGE_BACKEND`, `VIDEOLAB_STORAGE_BUCKET`, `VIDEOLAB_STORAGE_ENDPOINT`, `VIDEOLAB_STORAGE_PREFIX`). Credentials must stay in the hosting secret store; VideoLab does not contact or register any provider.
- Do not claim generated videos are permanent until storage is configured.

## 7. Custom domain and HTTPS

Render provides an HTTPS URL by default. After the service is healthy, add your custom domain in the Render Dashboard and create the DNS records Render requests. No application change is required.

## 8. Updates

With Auto Deploy enabled, pushing to `main` rebuilds and restarts the service. Because task state is in memory, active jobs are lost on redeploy. Notify users before maintenance.

## 9. Troubleshooting

| Symptom | Check |
|---|---|
| Build fails | Review Docker build logs; confirm `requirements.txt` and Dockerfile are present |
| Health check fails | Confirm `/health` returns 200 and `PORT` is not overridden incorrectly |
| Login page shows but login fails | Verify admin env vars in Render Dashboard and restart service |
| “FFmpeg missing” | Confirm `FFMPEG_PATH` / `FFPROBE_PATH` or PATH inside container |
| YouTube “player response” | Open Settings → Chẩn đoán YouTube. Check `yt_dlp`, `yt_dlp_ejs`, Deno and `youtube_ready`; if all are OK, the Render IP is likely blocked by YouTube. This is not fixed by changing yt-dlp options |
| Uploads disappear | Expected with ephemeral filesystem; configure persistent storage |
| Tasks lost | Expected on restart; in-memory task manager |
