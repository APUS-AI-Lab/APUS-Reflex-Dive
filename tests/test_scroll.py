"""No desktop access: replace every native import with a local event recorder."""

import sys
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from reflexdive.mac import ax as mac_ax
from reflexdive.mac import scroll
from reflexdive.types import Candidate, Rect, WindowInfo

WIN = WindowInfo(37, 901, "Example", "test.example", "Books", Rect(40, 50, 640, 450))
AREA = Rect(40, 100, 640, 400)
BUTTON = Candidate(
    "c1", 1, "Preview", "Button", "ax", Rect(100, 250, 60, 40), Rect(140, 300, 60, 40), 180, 490
)


class Node:
    def __init__(self, role, rect, **props):
        self.rect = rect
        self.props = dict(AXRole=role, AXChildren=[], **props)
        self.actions = set()


def area(rect=AREA, value=0.25):
    node = Node("AXScrollArea", rect)
    bar = Node(
        "AXScrollBar",
        Rect(rect.right - 12, rect.y, 12, rect.h),
        AXValue=value,
        AXMinValue=0.0,
        AXMaxValue=1.0,
    )
    document = Node("AXGroup", replace(rect, h=rect.h * 3))
    node.props.update(AXVerticalScrollBar=bar, AXContents=[document], AXChildren=[bar, document])
    return node


def row(w=WIN):
    b = w.bounds
    return dict(
        kCGWindowBounds=dict(X=b.x, Y=b.y, Width=b.w, Height=b.h),
        kCGWindowNumber=w.window_id,
        kCGWindowOwnerPID=w.pid,
        kCGWindowName=w.title,
        kCGWindowLayer=w.layer,
        kCGWindowIsOnscreen=True,
    )


@pytest.fixture
def env(monkeypatch):
    view = area()
    root = Node("AXWindow", WIN.bounds, AXTitle=WIN.title)
    root.props["AXChildren"] = [view]
    app = Node("AXApplication", WIN.bounds, AXWindows=[root])
    a = SimpleNamespace(
        view=view,
        bar=view.props["AXVerticalScrollBar"],
        root=root,
        app=app,
        rows=[row()],
        pid=WIN.pid,
        trusted=True,
        post=True,
        recorded=True,
        held=False,
        flags=0,
        pointer=(17.0, 19.0),
        events=[],
        directed=[],
        restored=[],
        on_event=lambda event: None,
        settable=True,
    )

    def update(ref, key, val):
        ref.props[key] = val
        return 0

    a.hit = Node("AXButton", BUTTON.global_rect, AXWindow=root, AXTitle=BUTTON.label, AXEnabled=True)
    ax = SimpleNamespace(
        AXIsProcessTrusted=lambda: a.trusted,
        AXUIElementGetPid=lambda *_: (0, WIN.pid),
        AXUIElementCreateSystemWide=lambda: object(),
        AXUIElementCopyElementAtPosition=lambda *_: (0, a.hit),
        AXUIElementCreateApplication=lambda pid: app,
        AXUIElementCopyAttributeValue=lambda n, k, v: (0, n.props.get(k)),
        AXUIElementCopyActionNames=lambda n, v: (0, list(n.actions)),
        AXUIElementIsAttributeSettable=lambda n, k, b: (0, a.settable),
        AXUIElementSetAttributeValue=Mock(side_effect=update),
        AXUIElementPerformAction=Mock(return_value=0),
    )

    def post(tap, event):
        a.events.append(event)
        a.pointer = event["pt"]
        a.on_event(event)

    q = SimpleNamespace(
        CGSessionCopyCurrentDictionary=lambda: {"kCGSessionOnConsoleKey": True},
        kCGWindowListOptionOnScreenOnly=1,
        kCGWindowListExcludeDesktopElements=2,
        kCGNullWindowID=0,
        CGWindowListCopyWindowInfo=lambda *_: a.rows,
        CGPreflightScreenCaptureAccess=lambda: a.recorded,
        CGPreflightPostEventAccess=lambda: a.post,
        CGEventCreate=lambda _: SimpleNamespace(x=a.pointer[0], y=a.pointer[1]),
        CGEventGetLocation=lambda e: e,
        kCGEventMouseMoved=5,
        kCGEventLeftMouseDown=1,
        kCGEventLeftMouseUp=2,
        kCGMouseButtonLeft=0,
        kCGMouseEventWindowUnderMousePointer=91,
        kCGMouseEventWindowUnderMousePointerThatCanHandleThisEvent=92,
        kCGMouseEventClickState=1,
        kCGHIDEventTap=0,
        kCGScrollEventUnitPixel=0,
        kCGEventSourceStateHIDSystemState=1,
        kCGEventFlagMaskCommand=1,
        kCGEventFlagMaskShift=2,
        kCGEventFlagMaskControl=4,
        kCGEventFlagMaskAlternate=8,
        CGEventSourceButtonState=lambda *_: a.held,
        CGEventSourceFlagsState=lambda *_: a.flags,
        CGEventCreateMouseEvent=lambda src, kind, point, button: dict(type=kind, pt=point),
        CGEventCreateScrollWheelEvent=lambda src, unit, n, delta: dict(type="wheel", delta=delta),
        CGEventSetLocation=lambda e, pt: e.update(pt=pt),
        CGEventSetIntegerValueField=lambda e, k, v: e.update({k: v}),
        CGEventPost=post,
        CGEventPostToPid=lambda pid, e: a.directed.append((pid, e)),
        CGWarpMouseCursorPosition=lambda pt: a.restored.append(pt),
    )
    workspace = SimpleNamespace(frontmostApplication=lambda: SimpleNamespace(processIdentifier=lambda: a.pid))
    cocoa = SimpleNamespace(NSWorkspace=SimpleNamespace(sharedWorkspace=lambda: workspace))
    a.q, a.ax = q, ax
    monkeypatch.setitem(sys.modules, "ApplicationServices", ax)
    monkeypatch.setitem(sys.modules, "Quartz", q)
    monkeypatch.setitem(sys.modules, "AppKit", cocoa)
    monkeypatch.setattr(scroll, "_ax_rect", lambda _, el: el.rect)
    monkeypatch.setattr(mac_ax, "_ax_rect", lambda _, el: el.rect)
    monkeypatch.setattr(scroll.time, "sleep", lambda _: None)
    return a


def wheel(**kw):
    options = dict(direction="down", pages=0.75)
    options.update(kw)
    return scroll.scroll_window(WIN, **options)


def test_background_scroll_respects_page_units_and_readback(env):
    env.pid = 0
    targets = scroll.scroll_containers(WIN)
    assert len(targets) == 1
    assert (targets[0].role, targets[0].global_rect, targets[0].cid) == ("ScrollArea", AREA, "s0")
    assert wheel(target=targets[0]) == (True, "ax_scroll")
    assert env.bar.props["AXValue"] == 0.625
    assert wheel(direction="up", pages=1.0) == (True, "ax_scroll")
    assert env.bar.props["AXValue"] == 0.125
    assert not env.events


@pytest.mark.parametrize("direction,value", [("up", 0.0), ("down", 1.0)])
def test_boundary_never_injects_wheel(env, direction, value):
    env.bar.props["AXValue"] = value
    assert wheel(direction=direction, allow_mouse=True) == (False, "scroll_boundary")
    env.ax.AXUIElementSetAttributeValue.assert_not_called()
    assert not env.events


def test_no_duplicate_on_uncertain_write(env):
    env.ax.AXUIElementSetAttributeValue.side_effect = lambda *args: 0
    assert wheel(allow_mouse=True) == (False, "scroll_no_progress")
    env.ax.AXUIElementSetAttributeValue.assert_called_once()
    assert not env.events


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(pages=True),
        dict(pages="0.5"),
        dict(pages=0.24),
        dict(pages=1.1),
        dict(pages=float("nan")),
        dict(direction="sideways"),
    ],
)
def test_bad_input_rejected_before_native_write(env, kwargs):
    assert not wheel(**kwargs)[0]
    assert not env.events
    env.ax.AXUIElementSetAttributeValue.assert_not_called()


def test_nested_requires_unambiguous_target(env):
    other = area(Rect(90, 135, 300, 250))
    env.view.props["AXChildren"].append(other)
    outer, inner = scroll.scroll_containers(WIN)
    assert not wheel()[0]
    assert not wheel(target=BUTTON)[0]
    assert wheel(target=inner)[0]
    assert other.props["AXVerticalScrollBar"].props["AXValue"] == 0.625
    assert env.bar.props["AXValue"] == 0.25
    env.view.props["AXChildren"].remove(other)
    assert not wheel(target=inner, allow_mouse=True)[0]
    assert not env.events
    assert wheel(target=outer)[0]


def test_refuses_ambiguous_ax_window(env):
    env.app.props["AXWindows"].append(Node("AXWindow", WIN.bounds, AXTitle=WIN.title))
    assert not scroll.scroll_containers(WIN)
    assert not wheel(allow_mouse=True)[0]


def test_dry_run_no_write(env):
    assert wheel(dry_run=True) == (True, "dry_run")
    env.ax.AXUIElementSetAttributeValue.assert_not_called()
    assert not env.events


def test_foreground_gated_and_scoped(env):
    assert not wheel(foreground=True)[0]
    assert not env.events
    assert wheel(allow_mouse=True, foreground=True) == (True, "quartz_scroll")
    assert [e["type"] for e in env.events] == [5, "wheel"]
    assert env.events[-1]["delta"] == -300
    assert env.events[-1][91] == WIN.window_id
    assert env.restored == [(17.0, 19.0)]
    env.ax.AXUIElementSetAttributeValue.assert_not_called()


def test_missing_ax_scroll_requires_explicit_foreground_permission(env):
    env.settable = False
    assert not wheel()[0]
    assert wheel(direction="up", allow_mouse=True) == (True, "quartz_scroll")
    assert env.events[-1]["delta"] == 300


@pytest.mark.parametrize(
    "name,value",
    [
        ("pid", 0),
        ("flags", 8),
        ("held", True),
        ("post", False),
        ("recorded", False),
        ("trusted", False),
        ("rows", []),
        ("rows", [row(replace(WIN, pid=123))]),
        ("rows", [row(replace(WIN, title="Other"))]),
        ("rows", [row(replace(WIN, bounds=AREA))]),
        ("rows", [row(replace(WIN, window_id=65, layer=8)), row()]),
    ],
)
def test_obstruction_identity_permissions_and_takeover(env, name, value):
    setattr(env, name, value)
    assert not wheel(foreground=True, allow_mouse=True)[0]
    assert not scroll.foreground_click(WIN, BUTTON)[0]
    assert not env.events


def test_mouse_takeover_aborts_and_never_restores(env):
    env.on_event = lambda event: setattr(env, "pointer", (61, 65))
    assert not scroll.foreground_click(WIN, BUTTON)[0]
    assert [e["type"] for e in env.events] == [5]
    assert not env.restored


def test_changed_foreground_after_motion(env):
    env.on_event = lambda event: setattr(env, "pid", 500)
    assert not wheel(allow_mouse=True, foreground=True)[0]
    assert len(env.events) == 1 and not env.restored


def test_cancellation_after_down_always_releases_to_original_pid(env):
    assert not wheel(cancelled=lambda: True)[0]

    def stopped():
        return len(env.events) >= 2

    assert not scroll.foreground_click(WIN, BUTTON, cancelled=stopped)[0]
    assert [e["type"] for e in env.events] == [5, 1]
    assert len(env.directed) == 1 and env.directed[0][0] == WIN.pid
    assert env.directed[0][1]["type"] == 2 and not env.restored


def test_foreground_click_secure_guard_and_real_press_sequence(env):
    assert not scroll.foreground_click(WIN, replace(BUTTON, is_secure=True))[0]
    assert not scroll.foreground_click(WIN, replace(BUTTON, global_rect=Rect(-20, 0, 8, 8)))[0]
    assert scroll.foreground_click(WIN, BUTTON) == (True, "quartz_click")
    assert [e["type"] for e in env.events] == [5, 1, 2]
    assert env.restored == [(17.0, 19.0)]


def test_thumb_geometry_when_document_is_not_exposed(env):
    env.view.props["AXContents"] = []
    env.view.props["AXChildren"] = [env.bar]
    env.bar.props["AXChildren"] = [Node("AXValueIndicator", Rect(668, 110, 12, 200))]
    assert wheel(pages=0.5) == (True, "ax_scroll")
    assert env.bar.props["AXValue"] == 0.75


def test_page_action_only_when_advertised_and_full_page(env):
    env.view.props.pop("AXVerticalScrollBar")
    env.view.actions.add("AXScrollDownByPage")
    assert not wheel(pages=0.75)[0]
    assert wheel(pages=1) == (True, "ax_scroll_page")
    env.ax.AXUIElementPerformAction.assert_called_once_with(env.view, "AXScrollDownByPage")


def test_empty_and_untrusted_tree_never_falls_back_blindly(env):
    env.root.props["AXChildren"] = []
    assert not wheel(allow_mouse=True)[0]
    assert not env.events
    env.root.props["AXChildren"] = [env.root]
    assert not wheel(allow_mouse=True)[0]


def test_web_document_in_scroll_area_does_not_duplicate_region(env):
    env.view.props["AXChildren"].append(Node("AXWebArea", AREA))
    assert len(scroll.scroll_containers(WIN)) == 1


def test_nested_wheel_hit_point_avoids_sibling_or_declines(env):
    inner = area(Rect(200, 150, 340, 200))
    env.view.props["AXChildren"].append(inner)
    outer, inside = scroll.scroll_containers(WIN)
    assert wheel(target=outer, allow_mouse=True, foreground=True)[0]
    assert not inside.global_rect.contains(*env.events[-1]["pt"])
    assert wheel(target=inside, allow_mouse=True, foreground=True)[0]
    assert inside.global_rect.contains(*env.events[-1]["pt"])
    inner.rect = AREA
    assert not wheel(target=outer, allow_mouse=True, foreground=True)[0]


def test_ax_value_cannot_move_in_opposite_direction(env):
    def wrong(ref, key, val):
        ref.props[key] = 0
        return 0

    env.ax.AXUIElementSetAttributeValue.side_effect = wrong
    assert wheel(allow_mouse=True) == (False, "scroll_unconfirmed")
    assert not env.events


def test_revoke_before_ax_write(env):
    def revoke(*args):
        env.trusted = False
        return 0, True

    env.ax.AXUIElementIsAttributeSettable = revoke
    assert not wheel(allow_mouse=True)[0]
    env.ax.AXUIElementSetAttributeValue.assert_not_called()
    assert not env.events


def test_ax_ref_must_match_before_move(env):
    node = Node("AXButton", BUTTON.global_rect, AXTitle="New target", AXEnabled=True)
    button = replace(BUTTON, ax_ref=node)
    assert not scroll.foreground_click(WIN, button)[0]
    node.props.update(AXTitle=BUTTON.label, AXEnabled=False)
    assert not scroll.foreground_click(WIN, button)[0]
    assert not env.events


def test_owned_down_is_not_takeover(env):
    down = env.q.kCGEventLeftMouseDown
    env.q.CGEventSourceButtonState = lambda _, b: (
        b == 0 and bool(env.events) and env.events[-1]["type"] == down
    )
    assert scroll.foreground_click(WIN, BUTTON)[0]
    assert [e["type"] for e in env.events] == [5, 1, 2]


def test_user_intervention_never_warp_restores(env):
    def takeover(event):
        if event["type"] == 2:
            env.pointer = (99, 33)

    env.on_event = takeover
    scroll.foreground_click(WIN, BUTTON)
    assert not env.restored


def test_ax_write_error_does_not_trigger_global_second_attempt(env):
    env.ax.AXUIElementSetAttributeValue.side_effect = lambda *_: -25205
    assert wheel(allow_mouse=True) == (False, "ax_scroll_write_failed")
    assert not env.events


@pytest.fixture
def dock(env):
    # A system-owned, full-display Dock backdrop may cover the Quartz list,
    # while the actual AX hit is on the target window.
    env.dock_pid = 42
    env.dock_id = "com.apple.dock"
    env.binary = "/System/Library/CoreServices/Dock.app/Contents/MacOS/Dock"
    env.hit_pid = env.window_pid = WIN.pid
    env.dock = dict(
        kCGWindowOwnerName="程序坞",
        kCGWindowNumber=51,
        kCGWindowIsOnscreen=True,
        kCGWindowOwnerPID=env.dock_pid,
        kCGWindowLayer=20,
        kCGWindowAlpha=1.0,
        kCGWindowBounds=dict(X=0, Y=0, Width=1512, Height=982),
    )
    env.rows.insert(0, env.dock)
    env.q.kCGDockWindowLevelKey = 7
    env.q.CGWindowLevelForKey = lambda key: 20 if key == 7 else -1
    env.q.CGDisplayBounds = lambda display: SimpleNamespace(
        origin=SimpleNamespace(x=0, y=0), size=SimpleNamespace(width=1512, height=982)
    )
    cocoa = sys.modules["AppKit"]
    cocoa.NSScreen = SimpleNamespace(
        screens=lambda: [SimpleNamespace(deviceDescription=lambda: {"NSScreenNumber": 1})]
    )
    process = SimpleNamespace(
        bundleIdentifier=lambda: env.dock_id,
        executableURL=lambda: SimpleNamespace(path=lambda: env.binary),
        processIdentifier=lambda: env.dock_pid,
    )
    cocoa.NSRunningApplication = SimpleNamespace(
        runningApplicationWithProcessIdentifier_=lambda pid: process if pid == env.dock_pid else None
    )
    env.ax.AXUIElementCreateSystemWide = lambda: object()
    env.ax.AXUIElementCopyElementAtPosition = Mock(side_effect=lambda system, x, y, out: (0, env.hit))
    env.ax.AXUIElementGetPid = lambda e, out: (0, env.hit_pid if e is env.hit else env.window_pid)
    return env


def test_only_verified_dock_backdrop_allows_foreground_input(dock):
    assert wheel(allow_mouse=True, foreground=True) == (True, "quartz_scroll")
    assert [e["type"] for e in dock.events] == [5, "wheel"]
    assert dock.ax.AXUIElementCopyElementAtPosition.call_count >= 3
    dock.events.clear()
    assert scroll.foreground_click(WIN, BUTTON) == (True, "quartz_click")
    assert [e["type"] for e in dock.events] == [5, 1, 2]


@pytest.mark.parametrize(
    "fault",
    [
        "real_dock",
        "impersonator",
        "unknown_pid",
        "wrong_bundle",
        "layer",
        "opacity",
        "wrong_process",
        "wrong_window_process",
        "title",
        "bounds",
        "missing_window",
        "failed_hit",
        "extra_panel",
        "moved",
    ],
)
def test_dock_exception_requires_every_identity_and_hit_test(dock, fault):
    if fault == "real_dock":
        dock.dock["kCGWindowBounds"]["Height"] = 400
    elif fault == "impersonator":
        dock.binary = "/tmp/Dock.app/Contents/MacOS/Dock"
    elif fault == "unknown_pid":
        dock.dock["kCGWindowOwnerPID"] = 123
    elif fault == "wrong_bundle":
        dock.dock_id = "evil.dock"
    elif fault == "layer":
        dock.dock["kCGWindowLayer"] = 21
    elif fault == "opacity":
        dock.dock["kCGWindowAlpha"] = 0.9
    elif fault == "wrong_process":
        dock.hit_pid = dock.dock_pid
    elif fault == "wrong_window_process":
        dock.window_pid = 12
    elif fault == "title":
        dock.root.props["AXTitle"] = "Another"
    elif fault == "bounds":
        dock.root.rect = replace(WIN.bounds, x=41)
    elif fault == "missing_window":
        dock.hit.props["AXWindow"] = None
    elif fault == "failed_hit":
        dock.ax.AXUIElementCopyElementAtPosition.side_effect = lambda *_: (-25212, dock.hit)
    elif fault == "extra_panel":
        dock.rows.insert(1, row(replace(WIN, pid=123, window_id=900)))
    elif fault == "moved":
        dock.dock["kCGWindowBounds"]["X"] = 1
    assert scroll.foreground_click(WIN, BUTTON) == (False, "target_occluded")
    assert not dock.events


@pytest.mark.parametrize("change", ["pointer", "hit", "permission"])
def test_dock_exception_rechecked_before_each_event(dock, change):
    def after_move(event):
        if change == "pointer":
            dock.pointer = (87, 19)
        elif change == "hit":
            dock.hit_pid = dock.dock_pid
        else:
            dock.post = False

    dock.on_event = after_move
    assert not wheel(allow_mouse=True, foreground=True)[0]
    assert [e["type"] for e in dock.events] == [5]
    assert not dock.restored


@pytest.mark.parametrize("change", ["pid", "screen", "accessibility", "post", "cancel", "ax_error"])
def test_dock_hit_race_cannot_bypass_permission_or_cancellation(dock, change):
    stop = False

    def hit(*args):
        nonlocal stop
        if change == "pid":
            dock.pid = 420
        elif change == "screen":
            dock.recorded = False
        elif change == "accessibility":
            dock.trusted = False
        elif change == "post":
            dock.post = False
        elif change == "cancel":
            stop = True
        else:
            raise RuntimeError("accessibility timeout")
        return 0, dock.hit

    dock.ax.AXUIElementCopyElementAtPosition.side_effect = hit
    assert not scroll.foreground_click(WIN, BUTTON, cancelled=lambda: stop)[0]
    assert not dock.events and not dock.restored


def test_dock_cover_appearing_during_a_press_only_releases_to_original_process(dock):
    def new_target(e):
        if e["type"] == 1:
            dock.hit_pid = dock.dock_pid

    dock.on_event = new_target
    assert not scroll.foreground_click(WIN, BUTTON)[0]
    assert [event["type"] for event in dock.events] == [5, 1]
    assert len(dock.directed) == 1
    pid, release = dock.directed[0]
    assert pid == WIN.pid and release["type"] == 2 and release["pt"] == (-1, -1)
    assert not dock.restored


@pytest.mark.parametrize("fault", ["title", "minimized", "pid", "pid_error"])
def test_single_same_size_ax_window_requires_verified_identity(env, fault):
    # The selected Quartz window is still present but the only AX window can
    # belong to a different document (including a minimized one).
    env.ax.AXUIElementGetPid = Mock(return_value=(0, WIN.pid))
    if fault == "title":
        env.root.props["AXTitle"] = "Other document"
    elif fault == "minimized":
        env.root.props["AXMinimized"] = True
    elif fault == "pid":
        env.ax.AXUIElementGetPid.return_value = (0, WIN.pid + 1)
    else:
        env.ax.AXUIElementGetPid.return_value = (-25202, WIN.pid)
    regions = scroll.scroll_containers(WIN)
    ok, _ = wheel(allow_mouse=True)
    assert not ok and not regions
    assert env.bar.props["AXValue"] == 0.25 and not env.events
    env.ax.AXUIElementPerformAction.assert_not_called()


@pytest.mark.parametrize("where", ["inside_post", "after_down"])
def test_ctrl_c_while_button_down_releases_only_to_original_process(env, monkeypatch, where):
    def interrupt(*_):
        if env.events[-1]["type"] == env.q.kCGEventLeftMouseDown:
            raise KeyboardInterrupt

    if where == "inside_post":
        env.on_event = interrupt
    else:
        monkeypatch.setattr(scroll.time, "sleep", interrupt)
    with pytest.raises(KeyboardInterrupt):
        scroll.foreground_click(WIN, BUTTON)
    assert [event["type"] for event in env.events] == [5, 1]
    assert len(env.directed) == 1
    pid, event = env.directed[0]
    assert (pid, event["type"], event["pt"]) == (WIN.pid, 2, (-1, -1))
    assert not env.restored


@pytest.mark.parametrize("change", ["label", "disabled", "moved", "replacement"])
def test_hover_must_revalidate_the_control_under_pointer_before_mouse_down(env, change):
    ref = Node("AXButton", BUTTON.global_rect, AXWindow=env.root, AXTitle=BUTTON.label, AXEnabled=True)
    live = replace(BUTTON, ax_ref=ref)
    env.hit = ref
    env.ax.AXUIElementCreateSystemWide = lambda: object()
    env.ax.AXUIElementGetPid = lambda *_: (0, WIN.pid)
    env.ax.AXUIElementCopyElementAtPosition = lambda *_: (0, env.hit)

    def hover(event):
        if event["type"] != env.q.kCGEventMouseMoved:
            return
        if change == "label":
            ref.props["AXTitle"] = "Delete"
        elif change == "disabled":
            ref.props["AXEnabled"] = False
        elif change == "moved":
            ref.rect = replace(ref.rect, x=ref.rect.x + 100)
        else:
            # Another control covers the same point, with the old AX handle unchanged.
            env.hit = Node(
                "AXButton", BUTTON.global_rect, AXWindow=env.root, AXTitle="Delete", AXEnabled=True
            )

    env.on_event = hover
    assert not scroll.foreground_click(WIN, live)[0]
    assert [event["type"] for event in env.events] == [env.q.kCGEventMouseMoved]
    assert not env.directed


def test_hit_on_button_text_can_resolve_original_parent(env):
    original = env.hit
    env.hit = Node(
        "AXStaticText", BUTTON.global_rect, AXParent=original, AXWindow=env.root, AXValue=BUTTON.label
    )
    assert scroll.foreground_click(WIN, replace(BUTTON, ax_ref=original)) == (True, "quartz_click")
    assert [event["type"] for event in env.events] == [5, 1, 2]


@pytest.mark.parametrize(
    "fault", ["missing", "different_window", "unknown_control", "moved", "renamed", "secure", "wrong_pid"]
)
def test_ocr_requires_positive_hit_after_motion(env, fault):
    ocr = replace(BUTTON, source="ocr", role="OCRText")

    def change(e):
        if e["type"] != 5:
            return
        if fault == "missing":
            env.hit = None
        elif fault == "different_window":
            env.hit.props["AXWindow"] = Node("AXWindow", WIN.bounds, AXTitle="Other")
        elif fault == "unknown_control":
            env.hit.props["AXRole"] = "AXGroup"
        elif fault == "moved":
            env.hit.rect = replace(BUTTON.global_rect, x=500)
        elif fault == "renamed":
            env.hit.props["AXTitle"] = "Delete"
        elif fault == "secure":
            env.hit.props["AXSubrole"] = "AXSecureTextField"
        else:
            env.ax.AXUIElementGetPid = lambda *_: (0, WIN.pid + 1)

    env.on_event = change
    assert not scroll.foreground_click(WIN, ocr)[0]
    assert [event["type"] for event in env.events] == [5]


def test_verified_ocr_hit_and_matching_retained_control_are_clickable(env):
    for candidate in (replace(BUTTON, source="ocr", role="OCRText"), replace(BUTTON, ax_ref=env.hit)):
        env.events.clear()
        assert scroll.foreground_click(WIN, candidate) == (True, "quartz_click")
        assert [event["type"] for event in env.events] == [5, 1, 2]


@pytest.mark.parametrize("change", ["cancelled", "takeover", "revoked"])
def test_late_hit_cannot_outlive_consent(env, change):
    stopped = False

    def hit(*args):
        nonlocal stopped
        if change == "cancelled":
            stopped = True
        elif change == "takeover":
            env.pointer = (11, 13)
        else:
            env.post = False
        return 0, env.hit

    env.ax.AXUIElementCopyElementAtPosition = hit
    assert not scroll.foreground_click(WIN, replace(BUTTON, ax_ref=env.hit), cancelled=lambda: stopped)[0]
    assert [e["type"] for e in env.events] == [5]
    assert not env.restored


@pytest.mark.parametrize("change", ["role", "hidden", "window_minimized"])
def test_hover_same_ref_cannot_become_different_control(env, change):
    button = replace(BUTTON, ax_ref=env.hit)

    def mutate(e):
        if change == "role":
            env.hit.props["AXRole"] = "AXTextField"
        elif change == "hidden":
            env.hit.props["AXHidden"] = True
        else:
            env.root.props["AXMinimized"] = True

    env.on_event = mutate
    assert not scroll.foreground_click(WIN, button)[0]
    assert [e["type"] for e in env.events] == [5]


def test_lock_during_native_window_lookup_prevents_pending_scroll(env):
    # The initial root lookup sees a valid desktop. Lock during the final guard,
    # after reading the scrollbar but before issuing its AX write.
    lookup = env.q.CGWindowListCopyWindowInfo
    wheel_lookup = Mock(side_effect=lookup)

    def lock_on_dispatch(*args):
        rows = wheel_lookup(*args)
        if wheel_lookup.call_count == 2:
            env.q.CGSessionCopyCurrentDictionary = lambda: {"CGSSessionScreenIsLocked": True}
        return rows

    env.q.CGWindowListCopyWindowInfo = lock_on_dispatch
    assert not wheel()[0]
    assert env.bar.props["AXValue"] == 0.25
    assert not env.events
