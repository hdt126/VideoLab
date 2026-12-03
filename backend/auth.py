"""Lightweight authentication, session, CSRF and rate-limit helpers.

Uses only the Python standard library plus Flask. Designed for a single
administrator account provisioned through environment variables.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
import threading
import time
from functools import wraps

from flask import jsonify, redirect, request, session, url_for

import config

_DB_PATH = config.INSTANCE_DIR / "users.sqlite3"
_HASH_NAME = "pbkdf2_sha256"
_ITERATIONS = 200_000
_lock = threading.Lock()
_rate: dict[str, list[float]] = {}


def enabled() -> bool:
    """Authentication is ON by default; only local dev sets VIDEOLAB_AUTH=0."""
    return os.environ.get("VIDEOLAB_AUTH", "1") != "0"


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(_DB_PATH), timeout=10)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS users ("
        "username TEXT PRIMARY KEY, salt TEXT NOT NULL, hash TEXT NOT NULL, "
        "role TEXT NOT NULL DEFAULT 'admin', created_at REAL NOT NULL)"
    )
    conn.commit()
    return conn


def init_db() -> None:
    with _connect():
        pass


def _derive(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), _ITERATIONS
    ).hex()


def ensure_admin() -> bool:
    """Create or refresh the single admin from env vars. Never hardcode credentials.

    The environment is the source of truth: changing ``VIDEOLAB_ADMIN_PASSWORD``
    rotates the stored hash, and changing ``VIDEOLAB_ADMIN_USERNAME`` revokes the
    previous account instead of leaving a stale login behind.
    """
    username = (os.environ.get("VIDEOLAB_ADMIN_USERNAME") or "").strip()
    password = os.environ.get("VIDEOLAB_ADMIN_PASSWORD") or ""
    if not username or not password:
        return False
    with _lock, _connect() as conn:
        row = conn.execute("SELECT salt, hash FROM users WHERE username=?", (username,)).fetchone()
        if not row or not hmac.compare_digest(str(row[1]), _derive(password, str(row[0]))):
            salt = secrets.token_hex(16)
            conn.execute(
                "INSERT INTO users (username, salt, hash, role, created_at) VALUES (?,?,?,?,?) "
                "ON CONFLICT(username) DO UPDATE SET salt=excluded.salt, hash=excluded.hash, role='admin'",
                (username, salt, _derive(password, salt), "admin", time.time()),
            )
        conn.execute("DELETE FROM users WHERE username<>?", (username,))
    return True


def verify(username: str, password: str) -> bool:
    if not username or not password:
        return False
    with _connect() as conn:
        row = conn.execute("SELECT salt, hash FROM users WHERE username=?", (username,)).fetchone()
    if not row:
        return False
    return hmac.compare_digest(str(row[1]), _derive(password, str(row[0])))


def current_user() -> str | None:
    return session.get("vl_user")


def login_user(username: str) -> None:
    session["vl_user"] = username
    session.permanent = True


def logout_user() -> None:
    session.clear()


def csrf_token() -> str:
    token = session.get("vl_csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        session["vl_csrf"] = token
    return token


def validate_csrf(token: str | None) -> bool:
    expected = session.get("vl_csrf")
    return bool(expected and token and hmac.compare_digest(str(token), str(expected)))


def rate_limit(key: str, limit: int, window: int = 60) -> bool:
    """Return True when allowed, False when the limit is exceeded."""
    now = time.time()
    with _lock:
        bucket = _rate.setdefault(key, [])
        bucket[:] = [t for t in bucket if now - t < window]
        if len(bucket) >= limit:
            return False
        bucket.append(now)
        return True


def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not enabled() or current_user():
            return fn(*args, **kwargs)
        if request.path.startswith("/api/"):
            return jsonify({"error": "Chưa đăng nhập"}), 401
        return redirect(url_for("login"))

    return wrapped


init_db()
ensure_admin()
