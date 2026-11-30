# Security Policy

VideoLab supports two modes: a local single-user desktop mode and a web deployment mode with a single administrator account.

## Reporting a vulnerability

Report security issues privately using GitHub **Security → Report a vulnerability**. Do not open a public issue for exploitable vulnerabilities.

Include affected version/commit, reproduction steps, impact and a suggested fix if available.

## Implemented controls

- **Authentication** — one administrator account provisioned through `VIDEOLAB_ADMIN_USERNAME` / `VIDEOLAB_ADMIN_PASSWORD`. Passwords are stored as PBKDF2-SHA256 hashes with a per-user salt; credentials are never hardcoded.
- **Sessions** — Flask signed cookies with `HttpOnly` and `SameSite=Lax`, 12-hour lifetime.
- **CSRF** — state-changing requests require a session-bound token sent as `X-CSRF-Token` or form field `csrf_token`.
- **Rate limiting** — login is limited to 5 attempts/minute per address; other POST APIs to 300/minute.
- **SECRET_KEY** — read from `VIDEOLAB_SECRET_KEY`; a random value is generated if unset.
- **Upload validation** — extension allowlist, FFprobe verification that the file contains video, configurable size limit, random token filenames.
- **File access** — upload tokens use a strict format; output filenames are validated against traversal; no arbitrary directory listing.
- **Downloader SSRF guard** — localhost and private/link-local/reserved IP ranges are blocked unless `VIDEOLAB_ALLOW_LOCALHOST=1`.
- **Command safety** — every FFmpeg call uses argument lists with `shell=False`; no user-controlled command string is executed.
- **Headers** — `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, basic CSP, `Cache-Control: no-store` for APIs.
- **Logging** — method, path and status are logged without query strings, passwords, cookies or tokens. Stack traces are hidden unless `VIDEOLAB_DEBUG=1`.

## Web deployment notes

- Set `VIDEOLAB_AUTH=1` on public deployments and configure the admin credentials.
- Local `start.bat` sets `VIDEOLAB_AUTH=0` for convenience; do not use that mode on an unprotected network.
- Render's filesystem is ephemeral; uploads and outputs may be lost on restart. Use persistent/object storage before relying on long-term retention.
- Task state is in memory; a restart cancels running jobs. Use one Gunicorn worker unless task state is externalized.

## Out of scope

- DRM, paywalls or access-control bypass.
- Vulnerabilities in third-party sites reached by yt-dlp.
- Multi-user authorization/tenancy; this release has one admin account.

## Hardening checklist

1. Strong random `VIDEOLAB_SECRET_KEY`.
2. Strong admin password.
3. `VIDEOLAB_DEBUG=0`, `VIDEOLAB_ALLOW_LOCALHOST=0`.
4. HTTPS enabled at the platform layer.
5. Backups or object storage for user media.
