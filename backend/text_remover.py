"""Text Remover: region-based OpenCV inpainting with temporal consistency."""
from __future__ import annotations

import config
from backend import inpaint_engine
from backend.task_manager import Task


def remove_text(
    task: Task,
    input_path: str,
    regions,
    start: float = 0.0,
    end: float | None = None,
    normalized: bool = True,
    method: str = "telea",
    dilate: int = 7,
    radius: int = 3,
    temporal: bool = True,
    temporal_strength: float = 0.45,
    crf: int | None = None,
    preset: str | None = None,
) -> dict:
    settings = config.load_settings()
    return inpaint_engine.process_video(
        task,
        input_path,
        regions=regions,
        start=start,
        end=end,
        normalized=normalized,
        method=method,
        dilate=dilate,
        radius=radius,
        temporal=temporal,
        temporal_strength=temporal_strength,
        crf=int(crf if crf is not None else 18),
        preset=preset or settings["default_preset"],
        suffix="_cleaned",
        progress_message="Đang xóa chữ bằng OpenCV…",
    )


def preview(input_path: str, time_seconds: float, regions, normalized: bool = True,
            method: str = "telea", dilate: int = 7, radius: int = 3) -> dict:
    return inpaint_engine.preview_frame(
        input_path, time_seconds, regions,
        normalized=normalized, method=method, dilate=dilate, radius=radius,
    )
