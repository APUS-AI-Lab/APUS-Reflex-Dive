"""One active menu-bar task, controlled independently of the HTTP request thread."""

from __future__ import annotations

import threading
from dataclasses import dataclass, replace
from typing import Callable

from ..engine.session import TaskSession, TaskStopped
from ..types import WindowInfo


class TaskConflict(RuntimeError):
    pass


@dataclass(frozen=True)
class Request:
    window_id: int
    goal: str = ""
    mode: str = "background"
    voice: bool = False
    max_turns: int = 4
    force_planner: bool = False
    allow_mouse: bool = False
    foreground: bool = False

    def __post_init__(self):
        if type(self.window_id) is not int or self.window_id <= 0:
            raise ValueError("Select a visible window by ID")
        if self.mode not in ("background", "drive"):
            raise ValueError("Unknown control mode")
        if not all(
            type(flag) is bool for flag in (self.voice, self.force_planner, self.allow_mouse, self.foreground)
        ):
            raise ValueError("Expected boolean task flags")
        if not isinstance(self.goal, str) or len(self.goal) > 4096 or bool(self.goal.strip()) == self.voice:
            raise ValueError("Specify either a task goal or voice")
        if (self.allow_mouse and self.mode != "drive") or (self.foreground and not self.allow_mouse):
            raise ValueError("Foreground input requires an explicit pointer grant in Drive mode")

    @classmethod
    def parse(cls, body: dict) -> Request:
        try:
            return cls(**body)
        except TypeError as exc:
            raise ValueError("Invalid task fields") from exc


class TaskController:
    def __init__(
        self, execute: Callable, windows: Callable[[], list[WindowInfo]], listener_active: Callable[[], bool]
    ):
        self.listener_active = listener_active
        self.execute = execute
        self.windows = windows
        self.launch_lock = threading.RLock()
        self._device = threading.Lock()
        self.session: TaskSession | None = None
        self.request: Request | None = None

    def snapshot(self, task_id: str | None = None) -> dict | None:
        with self.launch_lock:
            s, r = self.session, self.request
            if task_id is not None and (not s or s.task_id != task_id):
                raise KeyError("No such task")
            if not s or not r:
                return None
            data = s.snapshot()
            # Never reactivate a microphone or reuse a previous recording on resume.
            if r.voice:
                data["can_resume"] = False
            return data | {
                "mode": r.mode,
                "voice": r.voice,
                "allow_mouse": r.allow_mouse,
                "foreground": r.foreground,
            }

    def _execute(self, s: TaskSession, r: Request):
        try:
            with self._device:
                s.check()
                result = self.execute(s, r)
                s.finish(result.status, result.notes)
                return result
        except TaskStopped as exc:
            s.finish(exc.status, str(exc))
        except Exception as exc:
            # Keep upstream payloads and secrets out of UI errors and snapshots.
            s.finish("failed", f"{type(exc).__name__}: check window, permissions and service")

    def _submit(self, s: TaskSession, r: Request) -> dict:
        self.session, self.request = s, r
        try:
            threading.Thread(target=self._execute, args=(s, r), name="rdive-task", daemon=True).start()
        except RuntimeError:
            s.finish("failed", "Unable to start task worker")
            raise
        return self.snapshot()

    def start(self, body: dict, *, synchronous: bool = False) -> dict:
        r = Request.parse(body)
        s = TaskSession(r.max_turns)
        with self.launch_lock:
            if self.listener_active():
                raise TaskConflict("Stop continuous listening before starting a task")
            if self.session and not self.session.snapshot()["terminal"]:
                raise TaskConflict("A task is already active")
            window = next((w for w in self.windows() if w.window_id == r.window_id and w.on_screen), None)
            if not window:
                raise ValueError("Select a visible window")
            s.bind(window)
            if not synchronous:
                return self._submit(s, r)
            self.session, self.request = s, r
        result = self._execute(s, r)
        data = result.public() if result else s.snapshot()
        return data | {"ok": s.status == "completed", "ms": s.snapshot()["elapsed_ms"]}

    def control(self, task_id: str, command: str, body: dict) -> dict:
        with self.launch_lock:
            snapshot = self.snapshot(task_id)
            revision = body.get("revision")
            if (
                command == "cancel"
                and snapshot["status"] == "cancelled"
                and type(revision) is int
                and revision == snapshot["revision"] - 1
                and body.keys() == {"revision"}
            ):
                return snapshot
            if type(revision) is not int or revision != snapshot["revision"]:
                raise TaskConflict("Task version changed. Refresh before continuing")
            if command in ("cancel", "pause") and body.keys() == {"revision"}:
                if command == "pause" and self.request.voice:
                    raise TaskConflict("Stop voice input and issue a new command")
                self.session.cancel(pause=command == "pause")
                return self.snapshot()
            if command != "resume" or body.keys() - {"allow_mouse", "foreground", "revision"}:
                raise ValueError("Unknown command or unexpected fields")
            if not snapshot["can_resume"] or self.listener_active():
                raise TaskConflict("This task cannot be resumed safely")
            # Reset both grants even when the old request was in foreground mode.
            r = replace(
                self.request,
                allow_mouse=body.get("allow_mouse", False),
                foreground=body.get("foreground", False),
            )
            return self._submit(self.session.resume(), r)

    def stop(self):
        with self.launch_lock:
            if self.session:
                self.session.cancel()
