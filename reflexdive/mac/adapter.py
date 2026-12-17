"""macOS native adapters implementing the shared `ScreenSource` & `ActionActuator` protocols."""

from __future__ import annotations

import time
from collections.abc import Callable

from ..core.events import EmergencyBrake
from ..types import Candidate, CapturedFrame, Rect, WindowInfo
from .ax import collect_window_candidates, press_candidate, set_candidate_text
from .capture import capture_display, capture_window, find_window, frontmost_app_name, list_windows
from .ocr import extract_ocr_candidates, merge_candidates
from .overlay import notify_macos, show_point_overlay


class MacScreenSource:
    """Native macOS ScreenCaptureKit + AXUIElement + Apple Vision OCR source."""

    source_id: str = "macos_sck_ax_vision"

    def list_windows(self, *, include_untitled: bool = False) -> list[WindowInfo]:
        return list_windows(include_untitled=include_untitled)

    def find_window(self, query: str) -> WindowInfo | None:
        return find_window(query)

    def frontmost_app_name(self) -> str:
        return frontmost_app_name()

    def capture_window(self, window: WindowInfo, *, max_edge: int = 1280) -> CapturedFrame:
        return capture_window(window, max_edge=max_edge)

    def capture_display(self, *, max_edge: int = 1280) -> CapturedFrame:
        return capture_display(max_edge=max_edge)

    def collect_candidates(
        self,
        frame: CapturedFrame,
        *,
        use_ocr: bool = True,
    ) -> tuple[list[Candidate], float, float]:
        t_ax = time.perf_counter()
        ax_cands = collect_window_candidates(frame.window) if frame.window is not None else []
        ax_ms = (time.perf_counter() - t_ax) * 1000.0

        ocr_cands: list[Candidate] = []
        ocr_ms = 0.0
        if use_ocr:
            t_ocr = time.perf_counter()
            ocr_cands = extract_ocr_candidates(frame)
            ocr_ms = (time.perf_counter() - t_ocr) * 1000.0

        merged = merge_candidates(ax_cands, ocr_cands)
        return merged, ax_ms, ocr_ms


class MacActionActuator:
    """Native macOS zero-focus-steal AXPress + AppKit Halo actuator with E-Stop interlock."""

    actuator_id: str = "macos_ax_press"

    def __init__(
        self,
        brake: EmergencyBrake | None = None,
        *,
        retained_only: bool = False,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> None:
        self._cancelled = cancelled
        self._retained_only = retained_only
        self._brake = brake or EmergencyBrake()

    def is_locked(self) -> bool:
        return self._brake.is_engaged or self._cancelled()

    def emergency_stop(self) -> None:
        self._brake.engage("MacActionActuator emergency stop")

    def click(
        self,
        candidate: Candidate,
        *,
        allow_mouse_fallback: bool = False,
    ) -> tuple[bool, str]:
        if self.is_locked():
            return False, f"blocked_by_emergency_stop: {self._brake.reason}"
        return press_candidate(
            candidate,
            allow_mouse_fallback=allow_mouse_fallback,
            retained_only=self._retained_only,
            cancelled=self.is_locked,
        )

    def type_text(
        self,
        candidate: Candidate,
        text: str,
        *,
        submit: bool = False,
    ) -> tuple[bool, str]:
        if self.is_locked():
            return False, f"blocked_by_emergency_stop: {self._brake.reason}"
        return set_candidate_text(candidate, text, submit=submit, cancelled=self.is_locked)

    def highlight(
        self,
        rect: Rect,
        *,
        label: str = "APUS Reflex",
        seconds: float = 3.5,
        color: str = "cyan",
        blocking: bool = False,
    ) -> None:
        show_point_overlay(rect, label=label, seconds=seconds, color=color, blocking=blocking)

    def notify(
        self,
        title: str,
        message: str,
        *,
        subtitle: str = "",
        sound: str = "Glass",
    ) -> None:
        notify_macos(title, message, subtitle=subtitle, sound=sound)
