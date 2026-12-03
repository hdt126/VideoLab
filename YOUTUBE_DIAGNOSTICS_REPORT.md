# YouTube Diagnostics & Preview-vs-Render Comparison

Branch: `fix/videolab-youtube-diagnostics` · PR: #3 · Base: `main`
Status date: 2026-12-02

> Scope: explain why YouTube Downloader works in the local preview but
> reported `YouTube không trả player response.` on Render, add safe
> diagnostics, and state clearly what has and has not been verified.

---

## 1. Preview environment (recorded evidence)

| Item | Value |
|---|---|
| Host | Windows 11 desktop, residential network |
| Branch / HEAD | `fix/videolab-youtube-diagnostics` (created from `62fdcc5`) |
| Python (project venv) | 3.10.9 (imports the repo's pinned yt-dlp only via `pip install --ignore-requires-python`; real-network tests used an isolated 3.11.9) |
| Python (isolated test) | 3.11.9 embd, temp dir `vl_yt_test/py311` |
| yt-dlp (repo venv) | 2026.10.21 |
| yt-dlp (tested stack) | 2026.11.23 |
| yt-dlp-ejs | 0.8.0 (temp site-packages) |
| Deno | 2.9.8 (temp, SHA256 verified) |
| Node | not installed |
| `cookies.txt` | absent; no cookie env override |
| Auth | `VIDEOLAB_AUTH=0` (desktop mode) |
| Result | analyze OK (`JVKE - golden hour` cover, 228 s, heights 1080…27); MP4 360p download OK (10,011,607 bytes, h264 + audio, ~227.857 s) |

## 2. Render configuration (from `render.yaml` / `Dockerfile`)

| Item | Render Free configuration |
|---|---|
| Runtime | Docker, `python:3.11-slim` base |
| Process | Gunicorn `gthread`, 1 worker, 8 threads |
| yt-dlp | `yt-dlp[default]>=2026.11.23,<2027` (includes `yt-dlp-ejs`) |
| Deno | 2.9.8, downloaded with SHA256 verification |
| FFmpeg | `/usr/bin/ffmpeg`, `/usr/bin/ffprobe` |
| Auth | `VIDEOLAB_AUTH=1`, admin credentials in Dashboard (`sync: false`) |
| Cloud caps | workers 1, upload 100 MB, pending tasks 10, `VIDEOLAB_CLOUD=1` |
| Network egress | Render datacenter IP |
| Storage | ephemeral filesystem |
| Cookies | none by default; optional Secret File via `VIDEOLAB_COOKIE_FILE` |
| Health check | `/health` → `{"ok": true}` |

### Differences that matter

| Dimension | Preview | Render | Impact |
|---|---|---|---|
| Public IP | Residential ISP | Datacenter | **Primary suspect** for player-response rejection |
| Python | 3.10.9 / 3.11.9 | 3.11 | Not a cause (both supported by pinned yt-dlp) |
| Deno / EJS | temp 2.9.8 / 0.8.0 | image 2.9.8 / bundled | Equivalent |
| Code commit | branch `bb8fee7`+ | unknown (no SHA supplied) | Render may run older code without the runtime guard |
| Auth | off | on | Only affects test procedure, not extraction |
| Storage | local disk | ephemeral | Unrelated to player response |

## 3. Root-cause analysis

1. `ERROR_MESSAGES["player_response"]` produced the exact string
   `YouTube không trả player response.`, so the raised error was
   `Failed to extract any player response`.
2. Both yt-dlp `2026.10.21` and `2026.11.23` emit, immediately before that
   raise:
   `All player responses are invalid. Your IP is likely being blocked by Youtube`
   — but as a **warning**, which the old code discarded (`no_warnings=True`
   and no logger).
3. Therefore the old classifier saw only the generic error and blamed
   dependencies, even when yt-dlp, `yt-dlp-ejs` and Deno were correct.
4. On a residential IP the same stack succeeds, so a missing package is
   **not** sufficient to reproduce the failure.
5. Conclusion: the leading cause is YouTube rejecting the Render
   datacenter IP. This is **not proven** for the specific Render service,
   because no dashboard, logs, or deployed commit SHA were available.

### 3.1 Follow-up evidence from the live Render service

The owner deployed merge commit `cbec181` and reported these facts:

| Item | Value |
|---|---|
| Deployed commit | `cbec181` (merge of PR #3) |
| Python / yt-dlp / yt-dlp-ejs | 3.11.18 / 2026.11.23 / 0.8.0 |
| Deno | 2.9.8, `executes: true` |
| Node | not found (expected: Deno is the primary runtime) |
| `youtube_ready` | `true` |
| Cookie | not used |
| Real analyze with a public URL | **still fails** with `Failed to extract any player response` |

This rules out the runtime/dependency hypothesis for the deployed service:
the environment reports ready and Deno executes, yet YouTube still returns no
player response. The remaining cause is YouTube-side refusal for that egress
IP, but the exact sub-reason (consent, bot check, client refusal) is only
visible in yt-dlp's verbose per-client output. The next section adds that
evidence path inside the app itself.

## 4. What this branch changes

- Captures yt-dlp warnings through a sanitizing logger and classifies the
  hidden IP-block warning as `ip_blocked`.
- Exposes `GET /api/downloader/diagnostics` and a Settings card with
  Python / yt-dlp / yt-dlp-ejs / Deno / Node versions, execute checks,
  cookie presence (configured / source / filename only), `youtube_ready`
  and cloud/render/commit flags.
- Adds `http_429`, `dns`, `network` categories and structured
  `DownloadError` diagnostics. An explicit HTTP 429 found in yt-dlp warnings
  now overrides the generic `Failed to extract any player response` text, so
  a hosting-IP rate limit is not misreported as a missing runtime. The
  `[pot] PO Token Providers: none` line is kept as information, not treated
  as an error.
- Supports an optional Render Secret File through `VIDEOLAB_COOKIE_FILE`.
  Contents are never logged, returned, or baked into the image.
- Redacts cookies, `Set-Cookie`, authorization/bearer tokens and URL query
  strings before any log line.
- Records the last extract/download failure in memory (sanitized) and shows
  it as **Lỗi gần nhất** in the Settings card, so the cause is visible
  without shell log access.
- Adds **Chẩn đoán sâu** (`POST /api/downloader/diagnostics/probe`): one
  verbose yt-dlp probe with a 30 s cooldown. It returns only filtered,
  sanitized debug lines about player responses, playability status, JS
  challenge/EJS and Deno, never cookies or tokens. The probe only accepts
  YouTube URLs, arms the cooldown only when a request will really be sent,
  and refreshes **Lỗi gần nhất** after a failed run.
- The `player_response` message now states that a ready runtime points to a
  server-IP refusal instead of instructing users to reinstall packages.
- Node shows **Không bắt buộc** when Deno is the working runtime, instead of
  a misleading red **Thiếu** badge.

## 5. Validation

| Check | Result |
|---|---|
| `compileall` (app, config, backend, tests) | PASS |
| Full unittest suite | 82 tests - OK (2 skipped locally) |
| `pip check` | PASS |
| Local `/health` | exactly `{"ok":true}` |
| `GET /api/downloader/diagnostics` | PASS — safe metadata only |
| Real YouTube analyze through new pipeline | PASS (Deno 2.9.8 + EJS 0.8.0) |
| Real YouTube MP4 download through new pipeline | PASS — 506,018-byte 144p MP4, h264 probed |
| `settings.js` syntax (Deno `new Function`) | PASS |
| GitHub Actions CI | see PR #3 checks |
| Render endpoint | **NOT VERIFIED** — no service URL, logs, or deployed SHA |

## 6. How to verify on Render after deploy

1. Open the service, sign in, then **Settings → Chẩn đoán YouTube** (or
   `GET /api/downloader/diagnostics`).
2. Confirm `youtube_ready: true`, `deno.executes: true`,
   `ejs_available: true`, and that `environment.commit` matches the
   deployed commit.
3. Retry a public YouTube URL. If it still fails as `ip_blocked`, the
   hosting IP is the cause; the app reports it instead of blaming packages.
4. Optional: add a legitimate Netscape cookie file as a Render Secret File
   and set `VIDEOLAB_COOKIE_FILE`. Do not commit the file.

VideoLab does not use proxies, IP rotation, CAPTCHA evasion, DRM bypass or
paywall circumvention, and it never logs cookie contents.
