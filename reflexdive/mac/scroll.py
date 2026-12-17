"""Window-scoped vertical scrolling and guarded, explicitly requested mouse input.

A successful dispatch is NOT task completion. Re-observe the window after each
action and discard all remaining candidate IDs from the previous observation.
"""

from __future__ import annotations

import math
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from ..types import Candidate, Rect, WindowInfo
from .ax import INTERACTIVE_ROLES, _ax_actions, _ax_attr, _ax_rect, _best_label, _find_ax_window
from .capture import desktop_available

Cancel = Callable[[], bool]


class _Blocked(Exception):
    """Stop a native operation without retrying a possibly delivered input."""


def _hit_in_window(AS: Any, window: WindowInfo, point: tuple[float, float]) -> Any:
    err, hit = AS.AXUIElementCopyElementAtPosition(AS.AXUIElementCreateSystemWide(), *point, None)
    if err or hit is None or AS.AXUIElementGetPid(hit, None) != (0, window.pid):
        return None
    live = _ax_attr(AS, hit, "AXWindow")
    if (
        live is None
        or AS.AXUIElementGetPid(live, None) != (0, window.pid)
        or _ax_attr(AS, live, "AXMinimized")
        or str(_ax_attr(AS, live, "AXTitle") or "") != window.title
        or _ax_rect(AS, live) != window.bounds
    ):
        return None
    return hit


def _dock_backdrop(row: Any, rect: Rect, window: WindowInfo, point: tuple[float, float]) -> bool:
    """Recognize only a system Dock display backdrop with an exact AX target hit."""
    import AppKit
    import ApplicationServices as AS
    import Quartz as Q

    try:
        if (
            row.get("kCGWindowLayer") != Q.CGWindowLevelForKey(Q.kCGDockWindowLevelKey)
            or row.get("kCGWindowAlpha") != 1
            or not row.get("kCGWindowIsOnscreen")
            or not window.title
        ):
            return False
        pid = row["kCGWindowOwnerPID"]
        app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        if (
            not app
            or app.processIdentifier() != pid
            or app.bundleIdentifier() != "com.apple.dock"
            or app.executableURL().path() != "/System/Library/CoreServices/Dock.app/Contents/MacOS/Dock"
        ):
            return False
        for screen in AppKit.NSScreen.screens():
            b = Q.CGDisplayBounds(screen.deviceDescription()["NSScreenNumber"])
            if rect == Rect(b.origin.x, b.origin.y, b.size.width, b.size.height):
                break
        else:
            return False

        return _hit_in_window(AS, window, point) is not None
    except Exception:
        return False


def _guard(window: WindowInfo, cancelled: Cancel, point: tuple[float, float] | None = None) -> None:
    import ApplicationServices as AS
    import Quartz as Q

    if cancelled():
        raise _Blocked("cancelled")
    if not desktop_available():
        raise _Blocked("desktop_locked")
    if not AS.AXIsProcessTrusted() or not Q.CGPreflightScreenCaptureAccess():
        raise _Blocked("permission_denied")
    if point is not None:
        import AppKit

        front = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if not Q.CGPreflightPostEventAccess() or not front or front.processIdentifier() != window.pid:
            raise _Blocked("foreground_required")
        if not window.bounds.contains(*point):
            raise _Blocked("target_outside_window")
    # Use the actual stacking order. list_windows() drops small popups and panels.
    opts = Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements
    for row in Q.CGWindowListCopyWindowInfo(opts, Q.kCGNullWindowID) or []:
        b = row["kCGWindowBounds"]
        rect = Rect(b["X"], b["Y"], b["Width"], b["Height"])
        if row["kCGWindowNumber"] == window.window_id:
            if (
                row["kCGWindowOwnerPID"] != window.pid
                or rect != window.bounds
                or str(row.get("kCGWindowName") or "") != window.title
                or row.get("kCGWindowLayer", 0) != window.layer
                or not row.get("kCGWindowIsOnscreen", False)
                or not window.on_screen
            ):
                raise _Blocked("window_changed")
            if cancelled():
                raise _Blocked("cancelled")
            if not desktop_available():
                raise _Blocked("desktop_locked")
            return
        if point and rect.contains(*point) and row.get("kCGWindowAlpha", 1) > 0:
            if not _dock_backdrop(row, rect, window, point):
                raise _Blocked("target_occluded")
            if cancelled():
                raise _Blocked("cancelled")
            if (
                not AS.AXIsProcessTrusted()
                or not Q.CGPreflightScreenCaptureAccess()
                or not Q.CGPreflightPostEventAccess()
            ):
                raise _Blocked("permission_denied")
            front = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
            if not front or front.processIdentifier() != window.pid:
                raise _Blocked("foreground_required")
    raise _Blocked("window_not_visible")


def _intersection(a: Rect, b: Rect) -> Rect | None:
    x, y = max(a.x, b.x), max(a.y, b.y)
    w, h = min(a.right, b.right) - x, min(a.bottom, b.bottom) - y
    return Rect(x, y, w, h) if w >= 12 and h >= 12 else None


def _containers(window: WindowInfo, cancelled: Cancel) -> list[Candidate]:
    import ApplicationServices as AS

    _guard(window, cancelled)
    root = _find_ax_window(AS, window, enhance_ui=False)
    if root is None:
        raise _Blocked("ax_window_not_unique")
    wb = window.bounds
    queue = deque([(root, wb)])
    found = []
    deadline = time.monotonic() + 1.2
    for _ in range(1200):
        if not queue:
            return found
        if cancelled() or time.monotonic() > deadline:
            raise _Blocked("cancelled" if cancelled() else "scroll_tree_incomplete")
        el, clip = queue.popleft()
        if _ax_attr(AS, el, "AXHidden"):
            continue
        role = _ax_attr(AS, el, "AXRole")
        if role in ("AXScrollArea", "AXWebArea"):
            rect = _ax_rect(AS, el)
            if not rect or not (clip := _intersection(clip, rect)):
                continue
            # A web view often exposes its document and enclosing scroll area
            # at identical bounds. Do not offer the same viewport twice.
            if role == "AXScrollArea" or not any(c.global_rect == clip for c in found):
                local = Rect(clip.x - wb.x, clip.y - wb.y, clip.w, clip.h)
                i = len(found)
                label = (
                    _ax_attr(AS, el, "AXTitle") or _ax_attr(AS, el, "AXDescription") or f"Scroll area {i + 1}"
                )
                found.append(
                    Candidate(
                        f"s{i}",
                        i,
                        str(label)[:100],
                        "ScrollArea",
                        "ax",
                        local,
                        clip,
                        round(1000 * local.cx / wb.w),
                        round(1000 * local.cy / wb.h),
                        ax_ref=el,
                    )
                )
        # Rows and cells can be extremely numerous. Prefer visible children
        # when available, and never assume uniqueness if traversal is truncated.
        children = _ax_attr(AS, el, "AXVisibleChildren")
        if children is None:
            children = _ax_attr(AS, el, "AXChildren") or []
        queue.extend((child, clip) for child in children)
    raise _Blocked("scroll_tree_incomplete")


def scroll_containers(window: WindowInfo) -> list[Candidate]:
    """Expose only visible AX scroll regions. IDs are local to this observation."""
    try:
        return _containers(window, lambda: False)
    except Exception:
        return []


def _select(areas: list[Candidate], target: Candidate | None) -> Candidate:
    if target is not None:
        if target.is_secure:
            raise _Blocked("secure_target")
        rect = target.global_rect
        if target.role == "ScrollArea":
            areas = [c for c in areas if c.global_rect == rect and c.ax_ref == target.ax_ref]
        else:
            areas = [c for c in areas if c.global_rect.contains(rect.cx, rect.cy)]
    if len(areas) != 1:
        raise _Blocked("scroll_ambiguous" if areas else "scroll_target_unavailable")
    return areas[0]


def _position(AS: Any, bar: Any) -> float | None:
    v = _ax_attr(AS, bar, "AXValue")
    return float(v) if isinstance(v, (float, int)) and not isinstance(v, bool) and math.isfinite(v) else None


def _page_fraction(AS: Any, area: Candidate, bar: Any) -> float | None:
    """Fraction of the scrollable distance corresponding to one viewport."""
    ref, height = area.ax_ref, area.global_rect.h
    contents = _ax_attr(AS, ref, "AXContents") or _ax_attr(AS, ref, "AXChildren") or []
    total = max((r.h for child in contents if (r := _ax_rect(AS, child))), default=height)
    if total > height:
        return height / (total - height)
    # NSScrollView may omit a custom document view from the AX tree.
    # In that case the thumb/track ratio approximates viewport/document.
    track = _ax_rect(AS, bar)
    if track:
        for child in _ax_attr(AS, bar, "AXChildren") or []:
            if _ax_attr(AS, child, "AXRole") == "AXValueIndicator":
                thumb = _ax_rect(AS, child)
                if thumb and 0 < thumb.h < track.h:
                    return thumb.h / (track.h - thumb.h)
    return None


def _scroll_ax(
    window: WindowInfo, area: Candidate, direction: str, pages: float, cancelled: Cancel
) -> tuple[bool, str] | None:
    """Return None only if no AX write was attempted."""
    import ApplicationServices as AS

    ref = area.ax_ref
    bar = _ax_attr(AS, ref, "AXVerticalScrollBar")
    before = _position(AS, bar) if bar is not None else None
    sign = 1 if direction == "down" else -1
    if before is not None:
        lo = float(_ax_attr(AS, bar, "AXMinValue") or 0)
        hi = float(_ax_attr(AS, bar, "AXMaxValue") or 1)
        if not lo <= before <= hi or hi <= lo:
            raise _Blocked("scroll_position_invalid")
        if before == (hi if sign > 0 else lo):
            return False, "scroll_boundary"
        err, writable = AS.AXUIElementIsAttributeSettable(bar, "AXValue", None)
        if not err and writable:
            fraction = _page_fraction(AS, area, bar)
            if fraction is not None:
                delta = pages * fraction * (hi - lo)
                value = min(hi, max(lo, before + sign * delta))
                _guard(window, cancelled)
                if AS.AXUIElementSetAttributeValue(bar, "AXValue", value) != 0:
                    return False, "ax_scroll_write_failed"
                return _readback(AS, bar, before, sign, cancelled)
    # Only perform advertised page actions, never arbitrary selectors.
    action = "AXScrollDownByPage" if sign > 0 else "AXScrollUpByPage"
    if pages == 1 and action in _ax_actions(AS, ref):
        _guard(window, cancelled)
        if AS.AXUIElementPerformAction(ref, action) != 0:
            return False, "ax_scroll_action_failed"
        if before is not None:
            return _readback(AS, bar, before, sign, cancelled)
        return True, "ax_scroll_page"  # Requires fresh visible-row evidence.
    return None


def _readback(AS: Any, bar: Any, before: float, sign: int, cancelled: Cancel) -> tuple[bool, str]:
    for _ in range(5):
        if cancelled():
            return False, "cancelled"
        after = _position(AS, bar)
        if after is None or (after - before) * sign < 0:
            return False, "scroll_unconfirmed"
        if after != before:
            return True, "ax_scroll"
        time.sleep(0.04)
    return False, "scroll_no_progress"


def _wheel_point(area: Candidate, areas: list[Candidate]) -> tuple[float, float]:
    # An outer pane's centre may actually send events to a nested scroll view.
    r = area.global_rect
    others = [
        c.global_rect
        for c in areas
        if c is not area
        and not (c.global_rect.w * c.global_rect.h > r.w * r.h and _intersection(c.global_rect, r) == r)
    ]
    for dx, dy in ((0.5, 0.5), (0.15, 0.5), (0.85, 0.5), (0.5, 0.15), (0.5, 0.85)):
        point = (r.x + dx * r.w, r.y + dy * r.h)
        if not any(b.contains(*point) for b in others):
            return point
    raise _Blocked("scroll_target_obscured")


def _pointer(Q: Any) -> tuple[float, float]:
    p = Q.CGEventGetLocation(Q.CGEventCreate(None))
    return p.x, p.y


def _valid_control(AS: Any, c: Candidate) -> bool:
    ref = c.ax_ref
    role = str(_ax_attr(AS, ref, "AXSubrole") or _ax_attr(AS, ref, "AXRole") or "")
    if (
        role.removeprefix("AX") != c.role
        or _ax_rect(AS, ref) != c.global_rect
        or _ax_attr(AS, ref, "AXHidden")
        or not _ax_attr(AS, ref, "AXEnabled")
    ):
        return False
    label = _best_label(AS, ref)
    return label == c.label or (c.source == "merged" and not label)


def _still_under_pointer(window: WindowInfo, c: Candidate, point: tuple[float, float]) -> bool:
    """A hover can replace a control inside an otherwise unchanged window."""
    import ApplicationServices as AS

    hit = _hit_in_window(AS, window, point)
    # AppKit may hit the text inside a button. Never climb through a
    # different interactive element to find the previously selected control.
    for _ in range(5):
        if hit is None or _ax_attr(AS, hit, "AXHidden"):
            return False
        role = _ax_attr(AS, hit, "AXRole")
        if role in ("AXSecureTextField", "AXWindow") or _ax_attr(AS, hit, "AXSubrole") == "AXSecureTextField":
            return False
        if c.ax_ref is not None and hit == c.ax_ref:
            return _valid_control(AS, c)
        if role in INTERACTIVE_ROLES or "AXPress" in _ax_actions(AS, hit):
            if c.ax_ref is not None:
                return False
            # An OCR-only label needs independent confirmation at the click site.
            box = _ax_rect(AS, hit)
            return bool(
                box
                and box.contains(*point)
                and c.label
                and _best_label(AS, hit) == c.label
                and _ax_attr(AS, hit, "AXEnabled")
            )
        hit = _ax_attr(AS, hit, "AXParent")
    return False


def _mouse(
    window: WindowInfo,
    point: tuple[float, float],
    delta: int,
    cancelled: Cancel,
    *,
    target: Candidate | None = None,
) -> tuple[bool, str]:
    import Quartz as Q

    state = Q.kCGEventSourceStateHIDSystemState
    mask = (
        Q.kCGEventFlagMaskCommand
        | Q.kCGEventFlagMaskControl
        | Q.kCGEventFlagMaskAlternate
        | Q.kCGEventFlagMaskShift
    )
    original = _pointer(Q)

    def validate(expected, *, releasing=False):
        _guard(window, cancelled, point)
        if (
            math.dist(_pointer(Q), expected) > 1
            or Q.CGEventSourceFlagsState(state) & mask
            # Our own synthetic left-down may be reflected in the HID state.
            or any(Q.CGEventSourceButtonState(state, n) for n in range(1 if releasing else 0, 3))
        ):
            raise _Blocked("user_takeover")

    def event(kind, at):
        if kind is None:
            e = Q.CGEventCreateScrollWheelEvent(None, Q.kCGScrollEventUnitPixel, 1, delta)
            Q.CGEventSetLocation(e, at)
        else:
            e = Q.CGEventCreateMouseEvent(None, kind, at, Q.kCGMouseButtonLeft)
            if kind != Q.kCGEventMouseMoved:
                Q.CGEventSetIntegerValueField(e, Q.kCGMouseEventClickState, 1)
        for field in (
            Q.kCGMouseEventWindowUnderMousePointer,
            Q.kCGMouseEventWindowUnderMousePointerThatCanHandleThisEvent,
        ):
            Q.CGEventSetIntegerValueField(e, field, window.window_id)
        return e

    move = event(Q.kCGEventMouseMoved, point)
    act = event(None if delta else Q.kCGEventLeftMouseDown, point)
    release = None if delta else event(Q.kCGEventLeftMouseUp, point)
    validate(original)
    Q.CGEventPost(Q.kCGHIDEventTap, move)
    time.sleep(0.015)
    validate(point)
    if release is None:
        Q.CGEventPost(Q.kCGHIDEventTap, act)
    else:
        if target is None or not _still_under_pointer(window, target, point):
            raise _Blocked("target_changed")
        validate(point)
        try:
            Q.CGEventPost(Q.kCGHIDEventTap, act)
            time.sleep(0.015)
            validate(point, releasing=True)
            Q.CGEventPost(Q.kCGHIDEventTap, release)
        except BaseException:
            # Ctrl+C can arrive during the down post itself.
            # Pair an interrupted down only to the original process, away from
            # the control. Never send a global up to a newly foreground window.
            Q.CGEventSetLocation(release, (-1, -1))
            Q.CGEventPostToPid(window.pid, release)
            raise
    time.sleep(0.015)
    validate(point)
    Q.CGWarpMouseCursorPosition(original)
    return True, "quartz_scroll" if delta else "quartz_click"


def scroll_window(
    window: WindowInfo,
    *,
    direction: str,
    pages: float,
    target: Candidate | None = None,
    allow_mouse: bool = False,
    foreground: bool = False,
    dry_run: bool = False,
    cancelled: Cancel = lambda: False,
) -> tuple[bool, str]:
    if direction not in ("up", "down") or type(pages) not in (float, int) or not 0.25 <= pages <= 1:
        return False, "invalid_scroll"
    try:
        areas = _containers(window, cancelled)
        area = _select(areas, target)
        if dry_run:
            return True, "dry_run"
        if not foreground:
            result = _scroll_ax(window, area, direction, pages, cancelled)
            if result is not None:
                return result
        if not allow_mouse:
            return False, "scroll_requires_mouse_permission"
        delta = max(1, round(area.global_rect.h * pages))
        return _mouse(window, _wheel_point(area, areas), -delta if direction == "down" else delta, cancelled)
    except _Blocked as exc:
        return False, str(exc)
    except Exception as exc:
        return False, f"scroll_unavailable:{type(exc).__name__}"


def foreground_click(
    window: WindowInfo, candidate: Candidate, *, cancelled: Cancel = lambda: False
) -> tuple[bool, str]:
    """Caller must authorize a foreground click and revalidate the fresh candidate."""
    if candidate.is_secure or candidate.role in ("SecureTextField", "ScrollArea"):
        return False, "unsafe_target"
    try:
        if candidate.ax_ref is not None:
            import ApplicationServices as AS

            if not _valid_control(AS, candidate):
                return False, "target_changed"
        r = candidate.global_rect
        return _mouse(window, (r.cx, r.cy), 0, cancelled, target=candidate)
    except _Blocked as exc:
        return False, str(exc)
    except Exception as exc:
        return False, f"click_unavailable:{type(exc).__name__}"
