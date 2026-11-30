# Security Report — VideoLab

## Implemented controls

| Control | Status | Detail |
|---|---|---|
| Single-admin authentication | CONFIRMED | `backend/auth.py`, credentials only from `VIDEOLAB_ADMIN_USERNAME` / `VIDEOLAB_ADMIN_PASSWORD`; no default account/password; no public registration |
| Password hashing | CONFIRMED | PBKDF2-SHA256, per-user salt, 200,000 iterations, constant-time compare |
| Session cookies | CONFIRMED | `videolab_session`, `HttpOnly`, `SameSite=Lax`, 12h lifetime, `Secure` from `VIDEOLAB_COOKIE_SECURE` |
| Login redirect | CONFIRMED | `_safe_next()` only allows internal paths; rejects external URLs, `//host`, schemes and netlocs |
| Logout | CONFIRMED | POST only with CSRF token; session cleared; GET returns 405 |
| Login rate limit | CONFIRMED | 5 attempts/minute per address |
| General POST rate limit | CONFIRMED | 300 requests/minute per address |
| CSRF | CONFIRMED | Session-bound token in `<meta name="csrf-token">` and login form; `X-CSRF-Token` required for API POST/PUT/PATCH/DELETE |
| Route protection | CONFIRMED | `before_request` gates every path except `/login`, `/health`, `/static/`; unauthenticated API requests receive JSON 401, pages redirect to login |
| File access | CONFIRMED | Upload token regex, strict output filename validation, no directory listing |
| Downloader SSRF guard | CONFIRMED | localhost/private/link-local/reserved ranges blocked unless explicitly allowed for tests |
| Command safety | CONFIRMED | Every subprocess uses list arguments with `shell=False`; no user-supplied FFmpeg command string |
| Secret handling | CONFIRMED | `SECRET_KEY` from env; no secrets in repo; request logs contain method/path/status only |
| Health endpoint | CONFIRMED | Returns exactly `{"ok": true}`; no tasks, paths or dependency details |
| Resource caps | CONFIRMED | `VIDEOLAB_MAX_WORKERS`, `VIDEOLAB_MAX_UPLOAD_MB` cap Settings values at startup; cloud mode defaults to 1 task / 100 MB |
| Security headers | CONFIRMED | `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, basic CSP, `Cache-Control: no-store` for APIs |

## Tests

- 31/31 unit tests PASS, including auth, logout, CSRF, health safety and secure cookie flags.
- Browser smoke: unauthenticated `/` → `/login`, API → 401 JSON, `/health` → `{"ok":true}`, 0 console errors.
- Manual secret scan: only variable names/placeholders found; no values exposed.

## Not performed

- Gitleaks not installed; no third-party penetration test.
- Docker build and live Render service not tested.
- Multi-user authorization out of scope; single admin only.

## Deployment requirements

Set `VIDEOLAB_AUTH=1`, `VIDEOLAB_COOKIE_SECURE=1`, a strong `VIDEOLAB_SECRET_KEY`, and admin credentials in the hosting Dashboard. Keep `VIDEOLAB_DEBUG=0` and `VIDEOLAB_ALLOW_LOCALHOST=0`. Use platform-provided HTTPS.
