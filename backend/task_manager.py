"""Background task queue with progress reporting and cooperative cancellation."""
from __future__ import annotations

import os
import subprocess
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable

import config


class TaskCancelled(Exception):
    """Raised inside a worker when the user cancels a task."""


class TaskQueueFull(RuntimeError):
    """Raised when too many tasks are waiting/running on a small instance."""


@dataclass
class Task:
    id: str
    kind: str
    label: str
    meta: dict = field(default_factory=dict)
    status: str = "queued"
    progress: float = 0.0
    message: str = "Đang chờ xử lý"
    result: dict | None = None
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)
    processes: list[subprocess.Popen] = field(default_factory=list, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def check_cancelled(self) -> None:
        if self.cancelled:
            raise TaskCancelled()

    def update(self, progress: float | None = None, message: str | None = None) -> None:
        with self._lock:
            if self.cancelled:
                return
            if progress is not None:
                self.progress = max(0.0, min(100.0, float(progress)))
            if message is not None:
                self.message = message

    def register_process(self, process: subprocess.Popen) -> None:
        with self._lock:
            self.processes.append(process)
        if self.cancelled:
            _kill_process(process)

    def unregister_process(self, process: subprocess.Popen) -> None:
        with self._lock:
            if process in self.processes:
                self.processes.remove(process)

    def kill_processes(self) -> None:
        with self._lock:
            procs = list(self.processes)
            self.processes.clear()
        for proc in procs:
            _kill_process(proc)

    def to_dict(self) -> dict[str, Any]:
        data = {
            "id": self.id,
            "kind": self.kind,
            "label": self.label,
            "status": self.status,
            "progress": round(self.progress, 2),
            "message": self.message,
            "meta": self.meta,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "error": self.error,
        }
        if self.result is not None:
            data["result"] = self.result
        if self.started_at and self.finished_at:
            data["elapsed"] = round(self.finished_at - self.started_at, 1)
        return data


def _kill_process(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                timeout=10,
            )
        else:
            process.kill()
    except Exception:
        try:
            process.kill()
        except Exception:
            pass


class TaskManager:
    """Single-process task manager.

    Task state lives in this process (see ``backend/task_store.py`` for the
    future persistence contract). Keep the web server at one worker until a
    shared store such as Redis or a database is integrated.
    """

    def __init__(self, max_workers: int = 2, max_pending: int | None = None) -> None:
        self._tasks: dict[str, Task] = {}
        self._order: list[str] = []
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="videolab")
        self._max_workers = max_workers
        self._max_pending = max(1, int(max_pending or config.resource_limits()["max_pending_tasks"]))

    @property
    def max_workers(self) -> int:
        return self._max_workers

    @property
    def max_pending(self) -> int:
        return self._max_pending

    def set_max_workers(self, value: int) -> None:
        value = max(1, min(8, int(value)))
        if value == self._max_workers:
            return
        old = self._executor
        self._max_workers = value
        self._executor = ThreadPoolExecutor(max_workers=value, thread_name_prefix="videolab")
        old.shutdown(wait=False, cancel_futures=False)

    def submit(self, kind: str, label: str, worker: Callable[[Task], dict | None], meta: dict | None = None) -> Task:
        task = Task(id=uuid.uuid4().hex[:12], kind=kind, label=label, meta=meta or {})
        with self._lock:
            active = sum(1 for t in self._tasks.values() if t.status in ("queued", "running"))
            if active >= self._max_pending:
                raise TaskQueueFull(
                    f"Đang có {active} tác vụ chờ/xử lý. Giới hạn phiên bản này là {self._max_pending}. "
                    "Hãy đợi tác vụ hiện tại hoàn tất."
                )
            self._tasks[task.id] = task
            self._order.append(task.id)
            # Keep the in-memory history bounded.
            while len(self._order) > 300:
                oldest = self._order.pop(0)
                self._tasks.pop(oldest, None)
        self._executor.submit(self._run, task, worker)
        return task

    def _run(self, task: Task, worker: Callable[[Task], dict | None]) -> None:
        if task.cancelled:
            self._finish(task, "cancelled", "Đã hủy")
            return
        task.status = "running"
        task.started_at = time.time()
        task.update(0.5, "Đang khởi động…")
        try:
            result = worker(task)
            if task.cancelled:
                self._finish(task, "cancelled", "Đã hủy")
                return
            task.result = result or {}
            task.progress = 100.0
            task.message = task.result.get("message", "Hoàn tất")
            self._finish(task, "completed", task.message)
        except TaskCancelled:
            self._finish(task, "cancelled", "Đã hủy bởi người dùng")
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI
            message = str(exc).strip() or exc.__class__.__name__
            task.error = message
            task.message = message
            self._finish(task, "failed", message)
            if os.environ.get("VIDEOLAB_DEBUG"):
                traceback.print_exc()
        finally:
            task.kill_processes()

    def _finish(self, task: Task, status: str, message: str) -> None:
        task.status = status
        task.message = message
        task.finished_at = time.time()
        if status == "cancelled" and task.progress >= 100:
            task.progress = 99.0

    def get(self, task_id: str) -> Task | None:
        with self._lock:
            return self._tasks.get(task_id)

    def cancel(self, task_id: str) -> bool:
        task = self.get(task_id)
        if not task or task.status in ("completed", "failed", "cancelled"):
            return False
        task.cancel_event.set()
        task.message = "Đang hủy…"
        task.kill_processes()
        if task.status == "queued":
            self._finish(task, "cancelled", "Đã hủy")
        return True

    def remove(self, task_id: str) -> bool:
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return False
            if task.status in ("queued", "running"):
                return False
            self._tasks.pop(task_id, None)
            if task_id in self._order:
                self._order.remove(task_id)
            return True

    def list(self, kind: str | None = None, limit: int = 100) -> list[dict]:
        with self._lock:
            ids = list(reversed(self._order))
        tasks: list[dict] = []
        for task_id in ids:
            task = self._tasks.get(task_id)
            if not task:
                continue
            if kind and task.kind != kind:
                continue
            tasks.append(task.to_dict())
            if len(tasks) >= limit:
                break
        return tasks

    def stats(self) -> dict:
        with self._lock:
            tasks = list(self._tasks.values())
        counts = {"queued": 0, "running": 0, "completed": 0, "failed": 0, "cancelled": 0}
        for task in tasks:
            counts[task.status] = counts.get(task.status, 0) + 1
        return {
            "total": len(tasks),
            "counts": counts,
            "workers": self._max_workers,
        }

    def shutdown(self) -> None:
        for task in list(self._tasks.values()):
            if task.status in ("queued", "running"):
                task.cancel_event.set()
                task.kill_processes()
        self._executor.shutdown(wait=False, cancel_futures=True)


_limits = config.resource_limits()
manager = TaskManager(
    max_workers=_limits["max_workers"],
    max_pending=_limits["max_pending_tasks"],
)
