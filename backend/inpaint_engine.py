"""OpenCV inpainting engine shared by Text Remover and hard-subtitle removal.

The engine removes selected regions from video frames and writes a complete new
video (audio preserved). Two techniques are combined to limit flicker:

* mask tracking with dense optical flow (Farneback) so the removal area follows
  small camera/subject motion between frames;
* temporal blending of the inpainted result with the flow-warped previous
  result inside the removal area, weighted by flow reliability.

This is a best-effort restoration: complex, fast-changing backgrounds may still
show artefacts, which is clearly communicated in the UI.
"""
from __future__ import annotations

import base64
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

import cv2
import numpy as np

import config
from backend import ffmpeg_utils as ff
from backend.task_manager import Task, TaskCancelled


class InpaintError(RuntimeError):
    pass


def normalize_regions(regions, width: int, height: int, normalized: bool = True) -> list[tuple[int, int, int, int]]:
    if not regions:
        raise ValueError("Hãy chọn ít nhất một vùng cần xóa")
    if len(regions) > 50:
        raise ValueError("Tối đa 50 vùng cho mỗi lần xử lý")
    result: list[tuple[int, int, int, int]] = []
    for region in regions:
        try:
            x = float(region.get("x", 0))
            y = float(region.get("y", 0))
            w = float(region.get("w", 0))
            h = float(region.get("h", 0))
        except (AttributeError, TypeError, ValueError):
            continue
        if normalized or (0 <= x <= 1 and 0 <= y <= 1 and 0 < w <= 1 and 0 < h <= 1):
            x, w = x * width, w * width
            y, h = y * height, h * height
        x1 = int(round(max(0, min(width - 1, x))))
        y1 = int(round(max(0, min(height - 1, y))))
        x2 = int(round(max(0, min(width, x + w))))
        y2 = int(round(max(0, min(height, y + h))))
        if x2 - x1 >= 3 and y2 - y1 >= 3:
            result.append((x1, y1, x2 - x1, y2 - y1))
    if not result:
        raise ValueError("Vùng chọn không hợp lệ hoặc quá nhỏ")
    return result


def build_mask(width: int, height: int, regions: list[tuple[int, int, int, int]], dilate: int) -> np.ndarray:
    mask = np.zeros((height, width), dtype=np.uint8)
    for x, y, w, h in regions:
        mask[y:y + h, x:x + w] = 255
    dilate = max(0, min(80, int(dilate)))
    if dilate > 0:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (dilate * 2 + 1, dilate * 2 + 1))
        mask = cv2.dilate(mask, kernel, iterations=1)
    return mask


def _method(value: str) -> int:
    return cv2.INPAINT_NS if str(value).lower() in ("ns", "navier-stokes") else cv2.INPAINT_TELEA


def _open_capture(path: Path) -> cv2.VideoCapture:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise InpaintError("OpenCV không mở được video này. Hãy thử chuyển sang MP4 (H.264) trước.")
    return cap


def preview_frame(
    input_path: str,
    time_seconds: float,
    regions,
    normalized: bool = True,
    method: str = "telea",
    dilate: int = 7,
    radius: int = 3,
    max_width: int = 1280,
) -> dict:
    """Return original + inpainted JPEG frames (base64) for a single timestamp."""
    cap = _open_capture(Path(input_path))
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        if not (0.1 < fps < 1000):
            fps = 30.0
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        frame_index = max(0, int(float(time_seconds) * fps))
        if frame_count > 0:
            frame_index = min(frame_index, frame_count - 1)
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
        ok, frame = cap.read()
        if not ok or frame is None:
            # Retry near the beginning for odd containers.
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = cap.read()
        if not ok or frame is None:
            raise InpaintError("Không đọc được khung hình ở thời điểm đã chọn")
        height, width = frame.shape[:2]
        rects = normalize_regions(regions, width, height, normalized)
        mask = build_mask(width, height, rects, dilate)
        result = cv2.inpaint(frame, mask, max(1, min(20, int(radius))), _method(method))

        # Soft edge blend to avoid a visible rectangle.
        soft = cv2.GaussianBlur(mask, (0, 0), 1.5).astype(np.float32) / 255.0
        soft = soft[..., None]
        result = (result.astype(np.float32) * soft + frame.astype(np.float32) * (1 - soft)).astype(np.uint8)

        scale = min(1.0, max_width / max(1, width))
        if scale < 1.0:
            size = (max(2, int(width * scale)), max(2, int(height * scale)))
            frame_out = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
            result_out = cv2.resize(result, size, interpolation=cv2.INTER_AREA)
        else:
            frame_out, result_out = frame, result

        ok1, buf1 = cv2.imencode(".jpg", frame_out, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
        ok2, buf2 = cv2.imencode(".jpg", result_out, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
        if not (ok1 and ok2):
            raise InpaintError("Không tạo được ảnh xem trước")
        return {
            "time": frame_index / fps,
            "width": width,
            "height": height,
            "before": "data:image/jpeg;base64," + base64.b64encode(buf1.tobytes()).decode("ascii"),
            "after": "data:image/jpeg;base64," + base64.b64encode(buf2.tobytes()).decode("ascii"),
        }
    finally:
        cap.release()


def _warp_with_flow(flow: np.ndarray, image: np.ndarray, nearest: bool = False) -> np.ndarray:
    height, width = flow.shape[:2]
    grid_x, grid_y = np.meshgrid(np.arange(width, dtype=np.float32), np.arange(height, dtype=np.float32))
    map_x = grid_x + flow[..., 0]
    map_y = grid_y + flow[..., 1]
    interp = cv2.INTER_NEAREST if nearest else cv2.INTER_LINEAR
    return cv2.remap(image, map_x, map_y, interp, borderMode=cv2.BORDER_REPLICATE)


def _flow(prev_gray: np.ndarray, gray: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Compute flow on a downscaled image, return full-res flow + magnitude."""
    height, width = gray.shape[:2]
    scale = 1.0
    if width > 960:
        scale = 960.0 / width
    small_w = max(16, int(width * scale))
    small_h = max(16, int(height * scale))
    prev_small = cv2.resize(prev_gray, (small_w, small_h), interpolation=cv2.INTER_AREA)
    cur_small = cv2.resize(gray, (small_w, small_h), interpolation=cv2.INTER_AREA)
    small_flow = cv2.calcOpticalFlowFarneback(
        prev_small, cur_small, None,
        pyr_scale=0.5, levels=3, winsize=21, iterations=3,
        poly_n=5, poly_sigma=1.1, flags=0,
    )
    flow = cv2.resize(small_flow, (width, height), interpolation=cv2.INTER_LINEAR)
    flow[..., 0] *= width / small_w
    flow[..., 1] *= height / small_h
    magnitude = np.sqrt(flow[..., 0] ** 2 + flow[..., 1] ** 2)
    return flow, magnitude


def process_video(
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
    crf: int = 18,
    preset: str = "medium",
    suffix: str = "_clean",
    progress_message: str = "Đang xóa vùng chọn…",
) -> dict:
    source = Path(input_path)
    if not source.exists():
        raise FileNotFoundError("Tệp đầu vào không tồn tại")
    crf = max(0, min(35, int(crf)))
    temporal_strength = max(0.0, min(0.9, float(temporal_strength)))
    radius = max(1, min(20, int(radius)))

    cap = _open_capture(source)
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        if not (0.1 < fps < 1000):
            fps = 30.0
        reported_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        ok, first = cap.read()
        if not ok or first is None:
            raise InpaintError("Không đọc được khung hình đầu tiên của video")
        height, width = first.shape[:2]
        out_w, out_h = ff.even(width), ff.even(height)
        if out_w < 2 or out_h < 2:
            raise InpaintError("Kích thước video không hợp lệ")

        duration = reported_frames / fps if reported_frames > 0 else 0.0
        start_s = max(0.0, float(start or 0))
        end_s = float(end) if end not in (None, "", 0) else duration
        if duration and end_s > duration:
            end_s = duration
        if end_s and end_s <= start_s:
            raise ValueError("Thời gian kết thúc phải lớn hơn thời gian bắt đầu")
        start_frame = int(start_s * fps)
        end_frame = int(end_s * fps) if end_s else None
        total_to_process = max(1, (end_frame - start_frame) if end_frame else reported_frames)

        rects = normalize_regions(regions, width, height, normalized)
        static_mask = build_mask(width, height, rects, dilate)

        out = ff.output_file(task, f"{source.stem}{suffix}", ".mp4")
        limits = config.resource_limits()
        thread_args = ["-threads", str(limits["cpu_threads"])] if limits["cpu_threads"] else []
        cmd = [
            ff.ffmpeg(), "-hide_banner", "-nostdin", "-y",
            "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{out_w}x{out_h}", "-r", f"{fps:.6f}",
            "-i", "pipe:0",
            "-i", str(source),
            "-map", "0:v:0", "-map", "1:a:0?",
            "-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k",
            "-map_metadata", "1", "-metadata:s:v:0", "rotate=0",
            "-shortest", "-movflags", "+faststart",
            *thread_args,
            str(out),
        ]
        task.update(3, progress_message)
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        task.register_process(proc)
        stderr_tail: deque[str] = deque(maxlen=30)

        def read_stderr() -> None:
            assert proc.stderr is not None
            for line in proc.stderr:
                text = line.decode("utf-8", "replace").rstrip()
                if text:
                    stderr_tail.append(text)

        stderr_thread = threading.Thread(target=read_stderr, daemon=True)
        stderr_thread.start()

        prev_gray: np.ndarray | None = None
        prev_result: np.ndarray | None = None
        prev_mask: np.ndarray | None = None
        processed = 0
        index = 0
        frame = first
        last_update = time.time()
        started = time.time()
        failed = False

        try:
            while True:
                if task.cancelled:
                    raise TaskCancelled()
                if frame is None:
                    break
                if frame.shape[1] != width or frame.shape[0] != height:
                    frame = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
                if out_w != width or out_h != height:
                    frame_out = frame[:out_h, :out_w]
                else:
                    frame_out = frame

                if index >= start_frame and (end_frame is None or index < end_frame):
                    gray = cv2.cvtColor(frame_out, cv2.COLOR_BGR2GRAY)
                    union_mask = static_mask
                    warped_prev = None
                    warped_mask = None
                    reliability = None
                    if temporal and prev_gray is not None and prev_result is not None and prev_mask is not None:
                        flow, magnitude = _flow(prev_gray, gray)
                        warped_prev = _warp_with_flow(flow, prev_result)
                        warped_mask = _warp_with_flow(flow, prev_mask, nearest=True)
                        warped_mask = cv2.dilate(
                            warped_mask,
                            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)),
                        )
                        reliability = 1.0 / (1.0 + magnitude / 6.0)
                        union_mask = cv2.bitwise_or(static_mask, warped_mask)

                    inpainted = cv2.inpaint(frame_out, union_mask, radius, _method(method))

                    if warped_prev is not None and reliability is not None and warped_mask is not None:
                        alpha = (warped_mask.astype(np.float32) / 255.0) * reliability * temporal_strength
                        alpha = np.clip(alpha, 0.0, 0.85)[..., None]
                        blended = inpainted.astype(np.float32) * (1.0 - alpha) + warped_prev.astype(np.float32) * alpha
                        inpainted = np.clip(blended, 0, 255).astype(np.uint8)

                    soft = cv2.GaussianBlur(union_mask, (0, 0), 1.6).astype(np.float32) / 255.0
                    soft = soft[..., None]
                    result = (inpainted.astype(np.float32) * soft + frame_out.astype(np.float32) * (1.0 - soft))
                    frame_out = np.clip(result, 0, 255).astype(np.uint8)

                    prev_gray = gray
                    prev_result = inpainted
                    prev_mask = union_mask
                    processed += 1

                    now = time.time()
                    if now - last_update > 0.2:
                        pct = 5 + 93 * min(1.0, processed / total_to_process)
                        elapsed = max(0.01, now - started)
                        rate = processed / elapsed
                        task.update(pct, f"{progress_message} ({processed}/{total_to_process} khung, {rate:.1f} fps)")
                        last_update = now
                else:
                    prev_gray = None
                    prev_result = None
                    prev_mask = None

                try:
                    assert proc.stdin is not None
                    proc.stdin.write(frame_out.tobytes())
                except (BrokenPipeError, OSError):
                    raise InpaintError("FFmpeg dừng bất ngờ khi ghi video: " + (" | ".join(list(stderr_tail)[-3:]) or "unknown"))

                index += 1
                ok, frame = cap.read()
                if not ok:
                    break
        except Exception:
            failed = True
            raise
        finally:
            try:
                if proc.stdin:
                    proc.stdin.close()
            except Exception:
                pass
            try:
                proc.wait(timeout=120)
            except subprocess.TimeoutExpired:
                task.kill_processes()
                proc.wait(timeout=20)
            stderr_thread.join(timeout=3)
            for stream in (proc.stdin, proc.stderr):
                try:
                    if stream:
                        stream.close()
                except Exception:
                    pass
            task.unregister_process(proc)
            if failed or task.cancelled or proc.returncode not in (0, None):
                try:
                    out.unlink(missing_ok=True)
                except OSError:
                    pass

        if task.cancelled:
            out.unlink(missing_ok=True)
            raise TaskCancelled()
        if proc.returncode != 0:
            out.unlink(missing_ok=True)
            raise InpaintError("FFmpeg ghi video thất bại:\n" + "\n".join(list(stderr_tail)[-8:]))
        if processed == 0:
            out.unlink(missing_ok=True)
            raise ValueError("Không có khung hình nào nằm trong khoảng thời gian đã chọn")

        entry = ff.file_entry(out, f"{source.stem}{suffix}.mp4")
        task.update(100, "Xử lý hoàn tất")
        return {
            "message": "Xử lý hoàn tất",
            "outputs": [entry],
            "processed_frames": processed,
            "regions": len(rects),
            "start": start_s,
            "end": round(end_s, 3) if end_s else None,
            "temporal": temporal,
            "method": "Navier-Stokes" if _method(method) == cv2.INPAINT_NS else "Telea",
        }
    finally:
        cap.release()
