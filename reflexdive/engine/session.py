"""One version of a task. Cancellation and UI mutations share a dispatch boundary."""

from __future__ import annotations

import secrets
import threading
import time
from contextlib import contextmanager
from typing import Iterator

from ..config import Config
from ..core.privacy import evaluate_app_policy
from ..types import WindowInfo
from .loop import default_event_bus


class TaskStopped(RuntimeError):
    def __init__(self, reason: str, status: str = "paused"):
        super().__init__(reason)
        self.status = status


class TaskSession:
    """In-memory checkpoint. No screenshots, live AX handles or typed text in state."""

    def __init__(self, max_turns: int = 4):
        if type(max_turns) is not int or not 1 <= max_turns <= 16:
            raise ValueError("max_turns must be an integer from 1 to 16")
        self.max_turns = max_turns
        self.task_id = secrets.token_hex(12)
        self.revision = 1
        self.turns = 0
        self.target: WindowInfo | None = None
        self.pending = False
        self.actions: set[str] = set()
        self.clicks = 0
        self._resumed = False
        self._local_only = False
        self._read_only = False
        self.history: list[str] = []
        self.status = "queued"
        self.notes = ""
        self.evidence = ""
        self._lock = threading.RLock()
        self._dispatch_lock = threading.RLock()
        self._stop = threading.Event()
        self._brake = default_event_bus().brake
        self._generation = self._brake.generation
        if self._brake.is_engaged:
            self._stop.set()
        self._terminal = False
        self._started = time.monotonic()
        self._ended: float | None = None

    def bind(self, window: WindowInfo | None) -> None:
        if not window or not window.on_screen:
            raise TaskStopped("Select a visible target window")
        with self._lock:
            if self.target is None:
                self.target = window
            elif (window.window_id, window.pid, window.bundle_id) != (
                self.target.window_id,
                self.target.pid,
                self.target.bundle_id,
            ):
                raise TaskStopped("Window identity changed", "blocked")

    def authorize(self, window: WindowInfo, cfg: Config, *, write: bool = False, planning: bool = False):
        self.check()
        self.bind(window)
        policy = evaluate_app_policy(
            window, cfg.privacy_policies, include_defaults=cfg.include_default_privacy_guards
        )
        # Even the MLX *planner* uses a configurable HTTP endpoint. No auto fallback for local-only.
        local = cfg.backend == "mlx" and cfg.mlx_mode == "inprocess" and not planning
        if not policy.capture_allowed:
            raise TaskStopped(policy.reason, "blocked")
        with self._lock:
            # The title may change while recording or planning, or across a pause.
            self._local_only |= not policy.remote_allowed
            self._read_only |= not policy.act_allowed
            if write and self._read_only:
                raise TaskStopped("This task is read-only under the selected window policy", "blocked")
            if self._local_only and not local:
                raise TaskStopped(
                    "This task requires local-only processing under the window policy", "blocked"
                )

    def cancelled(self) -> bool:
        return self._stop.is_set() or self._brake.is_engaged or self._brake.generation != self._generation

    def check(self) -> None:
        if self._terminal:
            raise TaskStopped("Task is no longer active", self.status)
        if self.cancelled():
            raise TaskStopped("Task cancelled or emergency stop engaged", "cancelled")

    @contextmanager
    def dispatch(self) -> Iterator[None]:
        # Do not hold the lock during planning, model calls or a capture.
        with self._dispatch_lock:
            self.check()
            yield

    def wait(self, seconds: float) -> None:
        self._stop.wait(seconds)
        self.check()

    def next_turn(self) -> None:
        with self._lock:
            self.check()
            if self.turns >= self.max_turns:
                raise TaskStopped("Planning budget exhausted; goal not verified", "budget_exhausted")
            self.turns += 1

    def update(self, status: str, notes: str = "", *, evidence: str | None = None) -> None:
        with self._lock:
            self.check()
            self.status = status
            self.notes = notes
            if evidence is not None:
                self.evidence = evidence

    def finish(self, status: str, notes: str) -> None:
        with self._lock:
            if self._terminal:
                return
            self._terminal = True
            self.status = status
            self.notes = notes
            self._ended = time.monotonic()

    def cancel(self, *, pause: bool = False) -> None:
        # Stop the device immediately even when another thread is polling.
        # Wait for an in-flight operation to unwind before acknowledging it.
        with self._lock:
            self._stop.set()
            if not self._terminal or (not pause and self.status == "paused"):
                self.revision += 1
                self.status = "paused" if pause else "cancelled"
                self.notes = "Paused by user" if pause else "Stopped by user"
                self._terminal = True
                self._ended = time.monotonic()
        with self._dispatch_lock:
            pass

    def resume(self) -> TaskSession:
        with self._lock:
            if (
                self._resumed
                or self.status != "paused"
                or self.pending
                or self.turns >= self.max_turns
                or not self._terminal
            ):
                raise ValueError("Cannot resume an unverified action or exhausted task")
            self._stop.set()
            self._resumed = True
            s = TaskSession(self.max_turns)
            s._local_only = self._local_only
            s._read_only = self._read_only
            s.actions = self.actions.copy()
            s.clicks = self.clicks
            s.task_id = self.task_id
            s.revision = self.revision + 1
            s.turns = self.turns
            s._started = self._started
            s.target = self.target
            s.history = self.history.copy()
            s.evidence = self.evidence
            return s

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "task_id": self.task_id,
                "revision": self.revision,
                "status": self.status,
                "completed": self.status == "completed",
                "notes": self.notes,
                "evidence": self.evidence,
                "turns": self.turns,
                "max_turns": self.max_turns,
                "pending": self.pending,
                "window_id": self.target.window_id if self.target else None,
                "elapsed_ms": round(1000 * ((self._ended or time.monotonic()) - self._started)),
                "can_resume": not self._resumed
                and self._terminal
                and self.status == "paused"
                and not self.pending
                and self.turns < self.max_turns,
                "terminal": self._terminal,
            }
