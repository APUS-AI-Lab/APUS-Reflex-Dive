"""Platform-agnostic Sense / Act / Confirm protocols for Software & Hardware editions.

Recipes (`watch`, `voice`, `point`, `sweep`, `catch`, `do`, `guard`, `form`, `clip`)
program against these protocols rather than hardcoding macOS APIs so the exact same
decision logic powers:
  1. macOS Software Edition (`MacScreenSource` + `MacActionActuator`)
  2. Reflex Dock Hardware Edition (`HardwareCaptureSource` + `HardwareHIDActuator`)
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..types import Candidate, CapturedFrame, Rect, SafetyVerdict, WindowInfo


@runtime_checkable
class ScreenSource(Protocol):
    """Captures visual frames and extracts discrete UI candidates."""

    source_id: str

    def list_windows(self, *, include_untitled: bool = False) -> list[WindowInfo]: ...

    def find_window(self, query: str) -> WindowInfo | None: ...

    def frontmost_app_name(self) -> str: ...

    def capture_window(self, window: WindowInfo, *, max_edge: int = 1280) -> CapturedFrame: ...

    def capture_display(self, *, max_edge: int = 1280) -> CapturedFrame: ...

    def collect_candidates(
        self,
        frame: CapturedFrame,
        *,
        use_ocr: bool = True,
    ) -> tuple[list[Candidate], float, float]:
        """Return `(candidates, ax_ms, ocr_ms)`."""
        ...


@runtime_checkable
class ActionActuator(Protocol):
    """Executes UI actions, visual highlights, and physical/software emergency stops."""

    actuator_id: str

    def click(
        self,
        candidate: Candidate,
        *,
        allow_mouse_fallback: bool = False,
    ) -> tuple[bool, str]: ...

    def type_text(
        self,
        candidate: Candidate,
        text: str,
        *,
        submit: bool = False,
    ) -> tuple[bool, str]: ...

    def highlight(
        self,
        rect: Rect,
        *,
        label: str = "APUS Reflex",
        seconds: float = 3.5,
        color: str = "cyan",
        blocking: bool = False,
    ) -> None: ...

    def notify(
        self,
        title: str,
        message: str,
        *,
        subtitle: str = "",
        sound: str = "Glass",
    ) -> None: ...

    def emergency_stop(self) -> None: ...

    def is_locked(self) -> bool:
        """Return True if an emergency brake or physical privacy kill-switch is engaged."""
        ...


@runtime_checkable
class ConfirmationProvider(Protocol):
    """Requests explicit human confirmation for Yellow-zone / final-step actions."""

    def request_confirmation(
        self,
        action_summary: str,
        verdict: SafetyVerdict,
        *,
        timeout: float = 15.0,
    ) -> bool: ...
