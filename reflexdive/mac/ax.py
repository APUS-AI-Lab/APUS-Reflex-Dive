"""macOS Accessibility (AXUIElement) candidate extraction & silent background clicks.

Key advantage for APUS-Reflex-Dive:
- Reads interactive UI controls directly from a target process's Accessibility tree
  (even while the window sits in the background!).
- Executes `AXPress` directly on the retained `AXUIElementRef` — ZERO mouse movement
  and ZERO foreground focus steal.
"""

from __future__ import annotations

import math
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from ..types import Candidate, Rect, WindowInfo
from .capture import desktop_available

INTERACTIVE_ROLES = {
    "AXButton",
    "AXLink",
    "AXMenuItem",
    "AXMenuButton",
    "AXCheckBox",
    "AXRadioButton",
    "AXPopUpButton",
    "AXComboBox",
    "AXTabButton",
    "AXTextField",
    "AXSearchField",
    "AXTextArea",
    "AXSecureTextField",
    "AXSlider",
    "AXDisclosureTriangle",
    "AXIncrementor",
    "AXSegmentedControl",
}

SECONDARY_ROLES = {
    "AXRow",
    "AXCell",
}

CONTAINER_ROLES = {
    "AXWebArea",
    "AXScrollArea",
    "AXSplitGroup",
    "AXLayoutArea",
    "AXTabGroup",
    "AXToolbar",
    "AXList",
    "AXOutline",
    "AXTable",
    "AXGrid",
    "AXSplitter",
    "AXWindow",
    "AXSheet",
    "AXDrawer",
}


def is_trusted() -> bool:
    """Return True if this process has macOS Accessibility permission."""
    try:
        import ApplicationServices as AS

        return bool(AS.AXIsProcessTrusted())
    except Exception:
        return False


def _ax_attr(AS: Any, elem: Any, name: str) -> Any:
    try:
        err, val = AS.AXUIElementCopyAttributeValue(elem, name, None)
    except Exception:
        return None
    return val if err == 0 else None


def _ax_actions(AS: Any, elem: Any) -> set[str]:
    try:
        err, names = AS.AXUIElementCopyActionNames(elem, None)
    except Exception:
        return set()
    if err != 0 or not names:
        return set()
    return {str(n) for n in names}


def _ax_rect(AS: Any, elem: Any) -> Rect | None:
    pos = _ax_attr(AS, elem, "AXPosition")
    size = _ax_attr(AS, elem, "AXSize")
    if pos is None or size is None:
        return None
    try:
        ok_p, p = AS.AXValueGetValue(pos, AS.kAXValueCGPointType, None)
        ok_s, s = AS.AXValueGetValue(size, AS.kAXValueCGSizeType, None)
        if ok_p and ok_s and s.width > 1 and s.height > 1:
            return Rect(float(p.x), float(p.y), float(s.width), float(s.height))
    except Exception:
        return None
    return None


def _best_label(AS: Any, elem: Any) -> str:
    for attr in ("AXTitle", "AXDescription", "AXHelp", "AXPlaceholderValue", "AXValue"):
        val = _ax_attr(AS, elem, attr)
        if isinstance(val, str) and val.strip():
            return " ".join(val.split())[:100]
    return ""


def _find_ax_window(AS: Any, window: WindowInfo, *, enhance_ui: bool = True) -> Any:
    if not window.on_screen or window.pid <= 0:
        return None
    app = AS.AXUIElementCreateApplication(window.pid)
    # Wake Chromium/Electron web accessibility trees when not launched with special flags.
    if enhance_ui:
        try:
            AS.AXUIElementSetAttributeValue(app, "AXEnhancedUserInterface", True)
        except Exception:
            pass
    ax_windows = _ax_attr(AS, app, "AXWindows")
    if not ax_windows:
        return None

    # AXWindows has no public Quartz window ID. Never substitute the nearest
    # window if the selected one disappeared, moved, or became ambiguous.
    matches = []
    for ref in ax_windows:
        if _ax_rect(AS, ref) != window.bounds or _ax_attr(AS, ref, "AXMinimized"):
            continue
        title = str(_ax_attr(AS, ref, "AXTitle") or "")
        if window.title and title != window.title:
            continue
        matches.append(ref)
    if len(matches) != 1:
        return None
    try:
        err, pid = AS.AXUIElementGetPid(matches[0], None)
    except Exception:
        return None
    return matches[0] if not err and pid == window.pid else None


def _viewport(parent: Rect, area: Rect | None) -> Rect | None:
    if area is None or not all(math.isfinite(v) for v in (area.x, area.y, area.w, area.h)):
        return None
    x, y = max(parent.x, area.x), max(parent.y, area.y)
    w, h = min(parent.right, area.right) - x, min(parent.bottom, area.bottom) - y
    return Rect(x, y, w, h) if w > 0 and h > 0 else None


def collect_window_candidates(
    window: WindowInfo,
    *,
    max_nodes: int = 1200,
    max_candidates: int = 160,
    time_budget_s: float = 1.0,
) -> list[Candidate]:
    """Walk the target window's AX tree in BFS order and return interactive candidates.

    Prioritizes true leaf interactive controls (Button, Link, TextField, Tab, etc.) over
    structural table rows/cells so dense web tables do not exhaust the candidate budget
    before reaching per-row buttons, while still preserving labeled native rows/cells
    (such as Finder / System Settings sidebars).
    """
    if not is_trusted():
        return []
    try:
        import ApplicationServices as AS
    except Exception:
        return []

    root = _find_ax_window(AS, window)
    if root is None:
        return []

    wb = window.bounds
    win_area = max(1.0, wb.w * wb.h)
    queue: deque[tuple[Any, int, Rect]] = deque([(root, 0, wb)])
    visited = 0
    seen_keys: set[tuple[str, int, int, int, int]] = set()
    primary: list[Candidate] = []
    secondary: list[Candidate] = []
    deadline = time.monotonic() + max(0.15, time_budget_s)

    while queue and visited < max_nodes and len(primary) < max_candidates:
        if visited % 16 == 0 and time.monotonic() > deadline:
            break
        elem, depth, clip = queue.popleft()
        visited += 1
        if _ax_attr(AS, elem, "AXHidden"):
            continue

        role = "AXWindow"
        if depth > 0:
            role = str(_ax_attr(AS, elem, "AXRole") or "")
            rect = _ax_rect(AS, elem)
            if role in ("AXScrollArea", "AXWebArea"):
                viewport = _viewport(clip, rect)
                if viewport is None:
                    continue
                clip = viewport
            if rect is not None:
                # Do not expose hidden rows or partially visible controls. Keep
                # the original AX bounds for the subsequent identity check.
                if (
                    clip.contains(rect.x, rect.y)
                    and clip.contains(rect.right, rect.bottom)
                    and rect.w >= 8
                    and rect.h >= 8
                ):
                    subrole = str(_ax_attr(AS, elem, "AXSubrole") or "")
                    area_ratio = (rect.w * rect.h) / win_area
                    is_structural_container = (
                        role in CONTAINER_ROLES
                        or subrole.startswith("AXLandmark")
                        or subrole
                        in (
                            "AXDocument",
                            "AXGenericContainer",
                            "AXApplicationMain",
                            "AXApplicationBanner",
                            "AXApplicationNavigation",
                        )
                        or area_ratio >= 0.25
                        or (rect.w >= wb.w * 0.80 and rect.h >= wb.h * 0.25)
                    )
                    if not is_structural_container:
                        actions = _ax_actions(AS, elem)
                        label = _best_label(AS, elem)
                        is_secondary = role in SECONDARY_ROLES
                        is_group_wrapper = role == "AXGroup" and (
                            (not label and (rect.w >= 260 or rect.h >= 120))
                            or (rect.w >= 480 and rect.h >= 140)
                        )
                        is_primary = (
                            role in INTERACTIVE_ROLES
                            or (not is_secondary and "AXPress" in actions and not is_group_wrapper)
                            or subrole
                            in ("AXCloseButton", "AXMinimizeButton", "AXZoomButton", "AXSecureTextField")
                        )
                        keep_secondary = (
                            is_secondary
                            and bool(label)
                            and rect.w <= 420
                            and rect.h <= 120
                            and len(secondary) < 60
                        )
                        if is_primary or keep_secondary:
                            dedup_key = (
                                role,
                                int(round(rect.x / 4)),
                                int(round(rect.y / 4)),
                                int(round(rect.w / 4)),
                                int(round(rect.h / 4)),
                            )
                            if dedup_key not in seen_keys:
                                seen_keys.add(dedup_key)
                                lx = max(0.0, rect.x - wb.x)
                                ly = max(0.0, rect.y - wb.y)
                                local_rect = Rect(lx, ly, min(rect.w, wb.w - lx), min(rect.h, wb.h - ly))
                                nx = max(0, min(1000, int(round((local_rect.cx / max(1.0, wb.w)) * 1000))))
                                ny = max(0, min(1000, int(round((local_rect.cy / max(1.0, wb.h)) * 1000))))
                                short_role = (subrole or role).removeprefix("AX") or "Control"
                                is_secure = (
                                    role == "AXSecureTextField"
                                    or subrole == "AXSecureTextField"
                                    or "password" in label.lower()
                                    or "passcode" in label.lower()
                                    or "密码" in label
                                )
                                cand = Candidate(
                                    cid="c0",
                                    index=0,
                                    label=label,
                                    role=short_role,
                                    source="ax",
                                    local_rect=local_rect,
                                    global_rect=rect,
                                    norm_x=nx,
                                    norm_y=ny,
                                    ax_ref=elem,
                                    is_secure=is_secure,
                                )
                                if is_primary:
                                    primary.append(cand)
                                else:
                                    secondary.append(cand)

        if depth < 24:
            # An explicit empty visible list differs from an unsupported attribute.
            visible_first = role in ("AXScrollArea", "AXWebArea", "AXTable", "AXOutline", "AXList")
            first, fallback = (
                ("AXVisibleChildren", "AXChildren") if visible_first else ("AXChildren", "AXVisibleChildren")
            )
            children = _ax_attr(AS, elem, first)
            if children is None or (not visible_first and not children):
                children = _ax_attr(AS, elem, fallback)
            if children:
                for child in children:
                    queue.append((child, depth + 1, clip))

    combined = (primary + secondary)[:max_candidates]
    for idx, cand in enumerate(combined):
        cand.cid = f"c{idx}"
        cand.index = idx
    return combined


def read_window_texts(window: WindowInfo, *, max_nodes: int = 350) -> list[str]:
    """Read visible AX static text / values from a window (useful for AX verification)."""
    if not is_trusted():
        return []
    try:
        import ApplicationServices as AS
    except Exception:
        return []
    root = _find_ax_window(AS, window)
    if root is None:
        return []
    queue: deque[Any] = deque([root])
    texts: list[str] = []
    seen: set[str] = set()
    visited = 0
    while queue and visited < max_nodes:
        elem = queue.popleft()
        visited += 1
        label = _best_label(AS, elem)
        if label and label not in seen:
            seen.add(label)
            texts.append(label)
        children = _ax_attr(AS, elem, "AXChildren")
        if children:
            queue.extend(children)
    return texts


def press_candidate(
    candidate: Candidate,
    *,
    allow_mouse_fallback: bool = False,
    retained_only: bool = False,
    cancelled: Callable[[], bool] = lambda: False,
) -> tuple[bool, str]:
    """Click a candidate, strongly preferring silent background `AXPress` (zero focus steal)."""
    try:
        import ApplicationServices as AS
    except Exception as exc:
        return False, f"ApplicationServices unavailable: {exc}"

    if not desktop_available():
        return False, "desktop_locked"

    # 1. Direct AXPress on retained AX element (works on background windows!).
    if candidate.ax_ref is not None:
        try:
            if retained_only and not _ax_attr(AS, candidate.ax_ref, "AXEnabled"):
                return False, "ax_disabled_or_unavailable"
            # AXEnabled is a synchronous cross-process call. The user can stop while it waits.
            if cancelled():
                return False, "cancelled"
            if not desktop_available():
                return False, "desktop_locked"
            err = AS.AXUIElementPerformAction(candidate.ax_ref, "AXPress")
            if err == 0:
                return True, "ax_press_background"
        except Exception:
            pass

    if retained_only:
        return False, "retained_ax_press_failed"

    # 2. Try locating AX element at global coordinates and walking up ancestors for AXPress.
    gx, gy = candidate.global_rect.cx, candidate.global_rect.cy
    try:
        system = AS.AXUIElementCreateSystemWide()
        err, elem = AS.AXUIElementCopyElementAtPosition(system, gx, gy, None)
        cur = elem if err == 0 else None
        for _ in range(4):
            if cur is None:
                break
            if "AXPress" in _ax_actions(AS, cur):
                if cancelled():
                    return False, "cancelled"
                if not desktop_available():
                    return False, "desktop_locked"
                if AS.AXUIElementPerformAction(cur, "AXPress") == 0:
                    return True, "ax_press_at_point"
            cur = _ax_attr(AS, cur, "AXParent")
    except Exception:
        pass

    # 3. Optional Quartz mouse fallback (opt-in only; restores cursor position right after).
    if cancelled():
        return False, "cancelled"
    if not desktop_available():
        return False, "desktop_locked"
    if not allow_mouse_fallback:
        return False, "ax_press_unavailable (pass --allow-mouse to enable Quartz click fallback)"

    try:
        import Quartz as Q

        orig_event = Q.CGEventCreate(None)
        orig_pos = Q.CGEventGetLocation(orig_event) if orig_event is not None else None
        pt = Q.CGPoint(gx, gy)
        for etype in (Q.kCGEventMouseMoved, Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp):
            ev = Q.CGEventCreateMouseEvent(None, etype, pt, Q.kCGMouseButtonLeft)
            Q.CGEventPost(Q.kCGHIDEventTap, ev)
        if orig_pos is not None:
            restore = Q.CGEventCreateMouseEvent(None, Q.kCGEventMouseMoved, orig_pos, Q.kCGMouseButtonLeft)
            Q.CGEventPost(Q.kCGHIDEventTap, restore)
        return True, "quartz_click_restored_cursor"
    except Exception as exc:
        return False, f"quartz_click_failed: {exc}"


def set_candidate_text(
    candidate: Candidate,
    text: str,
    *,
    submit: bool = False,
    cancelled: Callable[[], bool] = lambda: False,
) -> tuple[bool, str]:
    """Set text on an AX text field in the background without stealing focus.

    Hard-blocks AXSecureTextField / password inputs.
    """
    if candidate.is_secure:
        return False, "blocked_secure_text_field"
    if candidate.ax_ref is None:
        return False, "ax_ref_unavailable_for_text_input"
    failure = "ax_set_value_failed"
    try:
        import ApplicationServices as AS

        if cancelled():
            return False, "cancelled"
        if not desktop_available():
            return False, "desktop_locked"
        err = AS.AXUIElementSetAttributeValue(candidate.ax_ref, "AXValue", str(text))
        if err != 0:
            return False, f"ax_set_value_error_{err}"
        if submit:
            # AXValue was already delivered. Cancellation must prevent the distinct submit operation.
            failure = "ax_value_set_but_confirm_failed"
            if cancelled() or not desktop_available():
                return False, "ax_value_set_but_confirm_cancelled"
            confirm = AS.AXUIElementPerformAction(candidate.ax_ref, "AXConfirm")
            if confirm != 0:
                return False, f"ax_value_set_but_confirm_failed_{confirm}"
        return True, "ax_set_value_background"
    except Exception as exc:
        return False, f"{failure}_{type(exc).__name__}"
