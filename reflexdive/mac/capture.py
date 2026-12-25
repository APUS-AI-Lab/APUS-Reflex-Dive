"""macOS native background window & display capture via ScreenCaptureKit + Quartz.

Uses `SCContentFilter.initWithDesktopIndependentWindow_` to capture ANY target
window cleanly in the background — even while obscured by other apps — without
stealing focus or touching the mouse cursor.
"""

from __future__ import annotations

import threading
import time
from typing import Any

from PIL import Image, ImageChops

from ..types import CapturedFrame, Rect, WindowInfo


class CaptureError(RuntimeError):
    """Raised when macOS screen/window capture fails (e.g. missing Screen Recording permission)."""


class CaptureTimeoutError(CaptureError):
    """系统未在限定时间内返回采集结果。"""


class ScreenRecordingPermissionError(CaptureError):
    """Raised when macOS TCC denies Screen Recording permission for the active process."""


SCREEN_RECORDING_PERMISSION_MSG = (
    "Screen Recording permission unavailable; grant access and restart APUS Reflex Dive"
)


def desktop_available() -> bool:
    """TCC may remain granted after the user has locked or left this console."""
    try:
        import Quartz as Q

        state = Q.CGSessionCopyCurrentDictionary()
        return bool(
            state
            and state.get("kCGSessionOnConsoleKey", True)
            and not state.get("CGSSessionScreenIsLocked", False)
        )
    except Exception:
        return False


def require_desktop() -> None:
    if not desktop_available():
        raise CaptureError("Desktop locked or unavailable")


def _wait_completion(fn: Any, timeout: float = 5.0) -> tuple[Any, ...]:
    done = threading.Event()
    box: dict[str, tuple[Any, ...]] = {}

    def handler(*args: Any) -> None:
        box["args"] = args
        done.set()

    fn(handler)
    if not done.wait(timeout):
        raise CaptureTimeoutError("ScreenCaptureKit capture timed out")
    return box["args"]


def _cgimage_to_pil(cgimage: Any) -> Image.Image:
    import Quartz as Q

    w = Q.CGImageGetWidth(cgimage)
    h = Q.CGImageGetHeight(cgimage)
    bpr = Q.CGImageGetBytesPerRow(cgimage)
    data = Q.CGDataProviderCopyData(Q.CGImageGetDataProvider(cgimage))
    img = Image.frombuffer("RGBA", (w, h), bytes(data), "raw", "BGRA", bpr, 1)
    return img.convert("RGB")


def _fit_size(w: int, h: int, max_edge: int) -> tuple[int, int]:
    w = max(2, int(w))
    h = max(2, int(h))
    if max_edge <= 0 or max(w, h) <= max_edge:
        return w, h
    scale = max_edge / float(max(w, h))
    return max(2, int(round(w * scale))), max(2, int(round(h * scale)))


def frontmost_app_name() -> str:
    """Return the localized name of the currently focused macOS app."""
    try:
        import AppKit

        app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        return str(app.localizedName() or "") if app is not None else ""
    except Exception:
        return ""


def screen_recording_granted() -> bool:
    """Return True if Screen Recording permission is currently granted."""
    try:
        import Quartz as Q

        return bool(Q.CGPreflightScreenCaptureAccess())
    except Exception:
        return False


def _screen_recording_preflight_denied() -> bool:
    """Return True only when Quartz explicitly reports Screen Recording is denied."""
    try:
        import Quartz as Q

        preflight = getattr(Q, "CGPreflightScreenCaptureAccess", None)
        if preflight is None:
            return False
        return not bool(preflight())
    except Exception:
        return False


def _is_screen_recording_permission_error(error: Any) -> bool:
    """Detect ScreenCaptureKit TCC / user-declined authorization failures."""
    if error is None:
        return False
    code_fn = getattr(error, "code", None)
    if callable(code_fn):
        try:
            if int(code_fn()) == -3801:
                return True
        except Exception:
            pass
    text = str(error).lower()
    return any(
        token in text
        for token in (
            "-3801",
            "declined",
            "permission",
            "not authorized",
            "not permitted",
            "unauthorized",
            "tcc",
        )
    )


def primary_display_bounds() -> tuple[Rect, float]:
    """Return (Rect in points, backing_scale_factor) for the main macOS display."""
    import Quartz as Q

    did = Q.CGMainDisplayID()
    b = Q.CGDisplayBounds(did)
    mode = Q.CGDisplayCopyDisplayMode(did)
    scale = 2.0
    if mode is not None:
        pw = Q.CGDisplayModeGetPixelWidth(mode)
        lw = Q.CGDisplayModeGetWidth(mode)
        if lw and pw:
            scale = float(pw) / float(lw)
    return Rect(float(b.origin.x), float(b.origin.y), float(b.size.width), float(b.size.height)), scale


def list_windows(*, include_untitled: bool = False, min_size: float = 80.0) -> list[WindowInfo]:
    """List visible macOS windows (normal layer) via Quartz without touching focus."""
    import AppKit
    import Quartz as Q

    if not desktop_available():
        return []
    opts = Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements
    raw_list = Q.CGWindowListCopyWindowInfo(opts, Q.kCGNullWindowID) or []

    bundle_cache: dict[int, str] = {}
    windows: list[WindowInfo] = []
    for entry in raw_list:
        layer = int(entry.get("kCGWindowLayer", 0))
        if layer != 0:
            continue
        bounds = entry.get("kCGWindowBounds") or {}
        w = float(bounds.get("Width", 0))
        h = float(bounds.get("Height", 0))
        if w < min_size or h < min_size:
            continue
        owner = str(entry.get("kCGWindowOwnerName") or "")
        title = str(entry.get("kCGWindowName") or "")
        if not include_untitled and not title and owner in ("Window Server", "Control Center", "Dock"):
            continue
        pid = int(entry.get("kCGWindowOwnerPID", 0))
        if pid not in bundle_cache:
            running = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
            bundle_cache[pid] = str(running.bundleIdentifier() or "") if running else ""
        windows.append(
            WindowInfo(
                window_id=int(entry.get("kCGWindowNumber", 0)),
                pid=pid,
                app_name=owner,
                bundle_id=bundle_cache[pid],
                title=title,
                bounds=Rect(float(bounds.get("X", 0)), float(bounds.get("Y", 0)), w, h),
                on_screen=bool(entry.get("kCGWindowIsOnscreen", True)),
                layer=layer,
            )
        )
    return windows


def find_window(query: str) -> WindowInfo | None:
    """Resolve a window by numeric ID, exact app name, or case-insensitive substring."""
    wins = list_windows(include_untitled=True)
    if not wins:
        return None
    q = (query or "").strip()
    if not q:
        return wins[0]

    # 1. Exact numeric window ID
    if q.isdigit():
        wid = int(q)
        for w in wins:
            if w.window_id == wid:
                return w
        return None  # Never reinterpret a closed numeric target as a title.

    ql = q.lower()
    # 2. Exact app name or title match (prefer largest area)
    exact = [w for w in wins if w.app_name.lower() == ql or w.title.lower() == ql]
    if exact:
        return max(exact, key=lambda w: w.bounds.w * w.bounds.h)

    # 3. Substring match on "app — title" or bundle ID
    partial = [
        w for w in wins if ql in w.app_name.lower() or ql in w.title.lower() or ql in w.bundle_id.lower()
    ]
    if partial:
        return max(partial, key=lambda w: w.bounds.w * w.bounds.h)
    return None


def _get_shareable_content() -> Any:
    import ScreenCaptureKit as SCK

    if _screen_recording_preflight_denied():
        raise ScreenRecordingPermissionError(SCREEN_RECORDING_PERMISSION_MSG)
    content, error = _wait_completion(
        lambda h: (
            SCK.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(
                True, False, h
            )
        )
    )
    if content is None:
        msg = f"Unable to read ScreenCaptureKit content (grant Screen Recording): {error}"
        if _is_screen_recording_permission_error(error):
            raise ScreenRecordingPermissionError(msg)
        raise CaptureError(msg)
    return content


def capture_window(
    window: WindowInfo,
    *,
    max_edge: int = 1280,
    shows_cursor: bool = False,
) -> CapturedFrame:
    """Capture a single macOS window cleanly in the background via ScreenCaptureKit."""
    import ScreenCaptureKit as SCK

    require_desktop()
    content = _get_shareable_content()
    sc_win = next((w for w in content.windows() if int(w.windowID()) == window.window_id), None)
    if sc_win is None:
        raise CaptureError(f"Window {window.window_id} ({window.display_label}) is no longer open")

    owner = sc_win.owningApplication()
    if owner is None or int(owner.processID()) != window.pid:
        raise CaptureError("Window ownership changed; select the target again")

    # Refresh live bounds in case the user moved/resized the window.
    frame = sc_win.frame()
    live_bounds = Rect(
        float(frame.origin.x),
        float(frame.origin.y),
        max(1.0, float(frame.size.width)),
        max(1.0, float(frame.size.height)),
    )
    live_win = WindowInfo(
        window_id=window.window_id,
        pid=window.pid,
        app_name=window.app_name,
        bundle_id=window.bundle_id,
        title=str(sc_win.title() or window.title),
        bounds=live_bounds,
        on_screen=bool(sc_win.isOnScreen()),
        layer=window.layer,
    )

    _, display_scale = primary_display_bounds()
    target_w, target_h = _fit_size(
        int(live_bounds.w * display_scale),
        int(live_bounds.h * display_scale),
        max_edge,
    )

    filt = SCK.SCContentFilter.alloc().initWithDesktopIndependentWindow_(sc_win)
    cfg = SCK.SCStreamConfiguration.alloc().init()
    cfg.setWidth_(target_w)
    cfg.setHeight_(target_h)
    cfg.setShowsCursor_(shows_cursor)
    cfg.setScalesToFit_(True)

    cgimg, error = _wait_completion(
        lambda h: SCK.SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_(
            filt, cfg, h
        )
    )
    if cgimg is None:
        msg = f"Window screenshot failed for {window.display_label}: {error}"
        if _is_screen_recording_permission_error(error):
            raise ScreenRecordingPermissionError(msg)
        raise CaptureError(msg)

    require_desktop()
    pil = _cgimage_to_pil(cgimg)
    return CapturedFrame(
        image=pil,
        bounds=live_bounds,
        window=live_win,
        scale_x=pil.width / live_bounds.w,
        scale_y=pil.height / live_bounds.h,
        captured_at=time.time(),
    )


def capture_display(
    *,
    max_edge: int = 1280,
    shows_cursor: bool = False,
) -> CapturedFrame:
    """Capture the main macOS display via ScreenCaptureKit."""
    import Quartz as Q
    import ScreenCaptureKit as SCK

    require_desktop()
    main_id = Q.CGMainDisplayID()
    bounds, scale = primary_display_bounds()
    content = _get_shareable_content()
    displays = list(content.displays() or [])
    if not displays:
        raise CaptureError("No shareable display found")
    # The shareable display array is not ordered by the user's primary monitor.
    sc_display = next((d for d in displays if d.displayID() == main_id), None)
    if sc_display is None or Q.CGMainDisplayID() != main_id:
        raise CaptureError("Main display changed or is not shareable")

    target_w, target_h = _fit_size(int(bounds.w * scale), int(bounds.h * scale), max_edge)
    filt = SCK.SCContentFilter.alloc().initWithDisplay_excludingApplications_exceptingWindows_(
        sc_display, [], []
    )
    cfg = SCK.SCStreamConfiguration.alloc().init()
    cfg.setWidth_(target_w)
    cfg.setHeight_(target_h)
    cfg.setShowsCursor_(shows_cursor)
    cfg.setScalesToFit_(True)

    cgimg, error = _wait_completion(
        lambda h: SCK.SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_(
            filt, cfg, h
        )
    )
    if cgimg is None:
        msg = f"Display screenshot failed: {error}"
        if _is_screen_recording_permission_error(error):
            raise ScreenRecordingPermissionError(msg)
        raise CaptureError(msg)

    require_desktop()
    if Q.CGMainDisplayID() != main_id:
        raise CaptureError("Main display changed during capture")
    pil = _cgimage_to_pil(cgimg)
    return CapturedFrame(
        image=pil,
        bounds=bounds,
        window=None,
        scale_x=pil.width / max(1.0, bounds.w),
        scale_y=pil.height / max(1.0, bounds.h),
        captured_at=time.time(),
    )


def frame_diff_score(prev: Image.Image | None, curr: Image.Image, *, color: bool = False) -> float:
    """Compute a fast (<3 ms) localized visual change score in [0.0, 1.0].

    Uses an 8x8 tile grid on a 128x128 grayscale thumbnail and returns the peak
    tile L1 difference so even a small status badge or corner 'Skip Ad' button
    immediately crosses threshold while static windows stay at 0.0.
    """
    if prev is None:
        return 1.0
    size = 128
    tile = 16
    # RGB avoids missing equal-luminance state changes (e.g. red -> green).
    mode = "RGB" if color else "L"
    a = prev.convert(mode).resize((size, size), Image.Resampling.BILINEAR)
    b = curr.convert(mode).resize((size, size), Image.Resampling.BILINEAR)
    diff = ImageChops.difference(a, b)
    if color:
        red, green, blue = diff.split()
        diff = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    peak = 0.0
    for ty in range(0, size, tile):
        for tx in range(0, size, tile):
            crop = diff.crop((tx, ty, tx + tile, ty + tile))
            hist = crop.histogram()
            mean = sum(i * count for i, count in enumerate(hist)) / (255.0 * tile * tile)
            if mean > peak:
                peak = mean
    return peak
