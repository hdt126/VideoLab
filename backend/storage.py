"""Storage abstraction with a local filesystem implementation.

The adapter keeps media paths out of the source tree and provides a single
place to swap in object storage later without changing feature modules.

Object storage is OPTIONAL and is only described by non-secret environment
variables here. No external service is contacted or registered by VideoLab.
"""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

import config


class LocalStorage:
    def __init__(self, base: Path | None = None) -> None:
        self.base = Path(base or config.BASE_DIR)

    def path(self, kind: str) -> Path:
        mapping = {
            "uploads": config.UPLOAD_DIR,
            "outputs": config.OUTPUT_DIR,
            "temp": config.TEMP_DIR,
            "logs": config.LOG_DIR,
        }
        if kind not in mapping:
            raise ValueError(f"Unknown storage kind: {kind}")
        target = Path(mapping[kind])
        target.mkdir(parents=True, exist_ok=True)
        return target

    def free_bytes(self, kind: str = "outputs") -> int:
        try:
            return shutil.disk_usage(self.path(kind)).free
        except OSError:
            return 0

    def is_low(self, threshold: int = 256 * 1024 * 1024, kind: str = "outputs") -> bool:
        free = self.free_bytes(kind)
        return free > 0 and free < threshold

    def cleanup_temp(self, hours: int | None = None) -> int:
        return config.cleanup_temp(hours)

    def safe_name(self, name: str) -> str:
        cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name or ""))
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
        return cleaned or "file"


storage = LocalStorage()


def storage_config() -> dict:
    """Non-secret configuration for a future object-storage adapter.

    Credentials are intentionally NOT read or stored here. If a cloud provider
    is added later, its secrets must come from the hosting platform's secret
    store, never from the repository.
    """
    return {
        "backend": (os.environ.get("VIDEOLAB_STORAGE_BACKEND") or "local").strip().lower(),
        "bucket": (os.environ.get("VIDEOLAB_STORAGE_BUCKET") or "").strip(),
        "endpoint": (os.environ.get("VIDEOLAB_STORAGE_ENDPOINT") or "").strip(),
        "prefix": (os.environ.get("VIDEOLAB_STORAGE_PREFIX") or "videolab").strip() or "videolab",
        "configured": bool(os.environ.get("VIDEOLAB_STORAGE_BACKEND")),
    }
