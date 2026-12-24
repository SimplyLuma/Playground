# SPDX-License-Identifier: Apache-2.0
"""Bounded worker lifecycle for concurrent MCP tool calls."""
from __future__ import annotations

import threading
import time
from typing import Callable


class ToolWorkerPool:
    def __init__(self, limit: int) -> None:
        self._slots = threading.BoundedSemaphore(limit)
        self._lock = threading.Lock()
        self._workers: list[threading.Thread] = []

    @property
    def workers(self) -> list[threading.Thread]:
        with self._lock:
            return list(self._workers)

    def submit(self, task: Callable[[], None], *, name: str) -> bool:
        if not self._slots.acquire(blocking=False):
            return False

        def run() -> None:
            try:
                task()
            finally:
                self._slots.release()

        worker = threading.Thread(target=run, daemon=True, name=name)
        with self._lock:
            self._workers = [existing for existing in self._workers if existing.is_alive()]
            self._workers.append(worker)
        try:
            worker.start()
        except BaseException:
            with self._lock:
                self._workers = [existing for existing in self._workers if existing is not worker]
            self._slots.release()
            raise
        return True

    def join(self, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        for worker in self.workers:
            if worker is not threading.current_thread():
                worker.join(timeout=max(0, deadline - time.monotonic()))
