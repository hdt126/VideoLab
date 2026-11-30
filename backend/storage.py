"""Storage abstraction with a local filesystem implementation.

The adapter keeps media paths out of the source tree and provides a single
place to swap in object storage later without changing feature modules.
"""
from __future__ import annotations

import shutil
import time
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
        return config.safe_filename(name) if hasattr(config, "safe_filename") else Path(name).name


storage = LocalStorage()
