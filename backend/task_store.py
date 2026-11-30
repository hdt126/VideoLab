"""Task storage contract for future distributed deployments.

The current TaskManager keeps task state in one worker process. This module
defines the minimal interface a Redis/database adapter must implement so the
manager can be migrated without changing API routes or the frontend.
"""
from __future__ import annotations

from typing import Any, Protocol


class TaskStore(Protocol):
    """Minimal contract for task persistence."""

    def save(self, task_id: str, data: dict[str, Any]) -> None: ...

    def get(self, task_id: str) -> dict[str, Any] | None: ...

    def list(self, kind: str | None = None, limit: int = 100) -> list[dict[str, Any]]: ...

    def delete(self, task_id: str) -> bool: ...


class InMemoryTaskStore:
    """Reference implementation used by the current single-worker deployment."""

    def __init__(self) -> None:
        self._tasks: dict[str, dict[str, Any]] = {}

    def save(self, task_id: str, data: dict[str, Any]) -> None:
        self._tasks[task_id] = data

    def get(self, task_id: str) -> dict[str, Any] | None:
        return self._tasks.get(task_id)

    def list(self, kind: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        items = [v for v in reversed(list(self._tasks.values())) if not kind or v.get("kind") == kind]
        return items[:limit]

    def delete(self, task_id: str) -> bool:
        return self._tasks.pop(task_id, None) is not None
