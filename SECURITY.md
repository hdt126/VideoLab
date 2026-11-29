# Security Policy

VideoLab is designed as a local, single-user desktop application. It binds to `127.0.0.1` by default and does not include authentication.

## Reporting a vulnerability

Please report security issues privately using GitHub's **Security → Report a vulnerability** feature. Do not open a public issue for exploitable vulnerabilities.

Include:

- affected version or commit,
- steps to reproduce,
- potential impact,
- suggested fix if available.

## Scope

- Command injection through user input.
- Path traversal in upload/output APIs.
- SSRF through the Downloader.
- Secret exposure in logs or API responses.
- Unsafe file handling.

## Out of scope

- DRM, paywalls, or access-control bypass (VideoLab does not implement them).
- Vulnerabilities in third-party sites that yt-dlp connects to.
- Issues requiring the attacker to already have local access to your machine.

## Hardening notes

- Keep `VIDEOLAB_ALLOW_LOCALHOST=0` unless testing locally.
- Set a strong `VIDEOLAB_SECRET_KEY` when deploying.
- Do not expose the app directly to the internet without authentication and HTTPS.
- Keep FFmpeg and Python dependencies updated.
