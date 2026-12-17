"""Core data structures shared across capture, perception, Reflex client, and recipes."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from PIL import Image


@dataclass(frozen=True)
class Rect:
    """Axis-aligned rectangle in macOS screen points (top-left origin)."""

    x: float
    y: float
    w: float
    h: float

    @property
    def cx(self) -> float:
        return self.x + self.w / 2.0

    @property
    def cy(self) -> float:
        return self.y + self.h / 2.0

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    def contains(self, px: float, py: float) -> bool:
        return self.x <= px <= self.right and self.y <= py <= self.bottom


@dataclass(frozen=True)
class WindowInfo:
    """Metadata for a macOS window discoverable via ScreenCaptureKit / Quartz."""

    window_id: int
    pid: int
    app_name: str
    bundle_id: str
    title: str
    bounds: Rect
    on_screen: bool = True
    layer: int = 0

    @property
    def display_label(self) -> str:
        t = self.title.strip()
        return f"{self.app_name} — {t}" if t else self.app_name


@dataclass
class Candidate:
    """A discrete interactive or visible UI target on screen (AX or Vision OCR).

    Up to 254 candidates are sent to APUS-Reflex as discrete `choice` options
    alongside a Set-of-Marks annotated frame, allowing sub-second grounding
    without waking a slow planner.
    """

    cid: str  # e.g. "c0", "c1"
    index: int
    label: str
    role: str  # e.g. "Button", "Link", "Text", "CloseButton", "SecureTextField"
    source: str  # "ax" | "ocr" | "merged"
    local_rect: Rect  # window-relative coordinates in points
    global_rect: Rect  # macOS global display coordinates in points
    norm_x: int  # 0..1000 horizontal center inside captured frame
    norm_y: int  # 0..1000 vertical center inside captured frame
    ax_ref: Any = field(default=None, repr=False, compare=False)
    is_secure: bool = False

    def prompt_line(self) -> str:
        clean = " ".join(self.label.split())[:80] or "(unlabeled)"
        sec = " [SECURE/PASSWORD]" if self.is_secure else ""
        return (
            f"[{self.index}] ({self.role}, {self.source}{sec}) "
            f"{clean!r} @({self.norm_x},{self.norm_y})"
        )


@dataclass
class CapturedFrame:
    """A captured window or display image plus coordinate geometry."""

    image: Image.Image
    bounds: Rect  # global bounds in macOS points
    window: WindowInfo | None = None
    scale_x: float = 1.0  # image_px / points
    scale_y: float = 1.0
    captured_at: float = 0.0

    def local_point_to_image(self, lx: float, ly: float) -> tuple[int, int]:
        return int(round(lx * self.scale_x)), int(round(ly * self.scale_y))

    def local_rect_to_image(self, r: Rect) -> tuple[int, int, int, int]:
        x1, y1 = self.local_point_to_image(r.x, r.y)
        x2, y2 = self.local_point_to_image(r.right, r.bottom)
        return x1, y1, x2, y2


@dataclass(frozen=True)
class SafetyVerdict:
    """Outcome of the hybrid deterministic + Reflex risk gate."""

    level: str  # "green" | "yellow" | "red"
    allowed: bool
    risk_prob: float
    reason: str
    hard_guard_triggered: bool = False
