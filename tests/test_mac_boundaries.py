"""Exercise native macOS boundaries in memory. No desktop, model or event access."""

import sys
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from reflexdive.mac import adapter, ax, capture
from reflexdive.types import Candidate, Rect, WindowInfo

WIN = WindowInfo(9, 52, "Reader", "test.reader", "Library", Rect(20, 30, 400, 200))
LOCAL = Rect(55, 40, 80, 30)
BOX = Rect(75, 70, 80, 30)
BUTTON = Candidate("c0", 0, "Preview", "Button", "ax", LOCAL, BOX, 238, 275, object())


def frame(rect):
    return NS(origin=NS(x=rect.x, y=rect.y), size=NS(width=rect.w, height=rect.h))


@pytest.fixture
def native(monkeypatch):
    state = {"kCGSessionOnConsoleKey": True}
    q = NS(
        CGSessionCopyCurrentDictionary=lambda: state,
        CGMainDisplayID=lambda: 17,
        CGDisplayBounds=lambda _: frame(Rect(0, 0, 1000, 500)),
        CGDisplayCopyDisplayMode=lambda _: object(),
        CGDisplayModeGetPixelWidth=lambda _: 2000,
        CGDisplayModeGetWidth=lambda _: 1000,
        CGImageGetWidth=lambda image: image.width,
        CGImageGetHeight=lambda image: image.height,
        CGImageGetBytesPerRow=lambda image: image.stride,
        CGImageGetDataProvider=lambda image: image,
        CGDataProviderCopyData=lambda image: image.data,
        CGEventPost=Mock(),
    )
    services = NS(
        AXIsProcessTrusted=lambda: True,
        AXUIElementPerformAction=Mock(return_value=0),
        AXUIElementSetAttributeValue=Mock(return_value=0),
        AXUIElementCopyAttributeValue=lambda element, key, out: (0, element.get(key)),
        AXUIElementCreateSystemWide=Mock(),
        AXUIElementCopyElementAtPosition=Mock(return_value=(1, None)),
    )
    sck = Mock()
    content = Mock()
    content.displays.return_value = [NS(displayID=lambda: 17)]
    sck.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_.side_effect = (
        lambda exclude, only, callback: callback(content, None)
    )

    def screenshot(filt, cfg, callback):
        w = cfg.setWidth_.call_args.args[0]
        h = cfg.setHeight_.call_args.args[0]
        # BGRA pixels and row alignment exercise the real Pillow decoder.
        data = (bytes([9, 21, 180, 255]) * w + b"\0" * 4) * h
        callback(NS(width=w, height=h, stride=w * 4 + 4, data=data), None)

    take = sck.SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_
    take.side_effect = screenshot
    appkit = Mock()
    for name, value in (
        ("Quartz", q),
        ("ApplicationServices", services),
        ("ScreenCaptureKit", sck),
        ("AppKit", appkit),
        ("Vision", None),
    ):
        monkeypatch.setitem(sys.modules, name, value)
    return NS(
        q=q,
        ax=services,
        state=state,
        sck=sck,
        content=content,
        take=take,
        appkit=appkit,
        source=adapter.MacScreenSource(),
        filt=sck.SCContentFilter.alloc.return_value,
    )


def test_lock_while_reading_ax_enabled_blocks_background_press(native):
    def locked_before_reply(*_):
        native.state["CGSSessionScreenIsLocked"] = True
        return 0, True

    native.ax.AXUIElementCopyAttributeValue = locked_before_reply
    ok, _ = adapter.MacActionActuator(retained_only=True).click(BUTTON, allow_mouse_fallback=True)
    assert not ok
    native.ax.AXUIElementPerformAction.assert_not_called()
    native.ax.AXUIElementCreateSystemWide.assert_not_called()
    native.q.CGEventPost.assert_not_called()


def test_primary_display_identity_overrides_shareable_list_order(native):
    secondary = NS(displayID=lambda: 22)
    primary = NS(displayID=lambda: 17)
    native.content.displays.return_value = [secondary, primary]
    image = native.source.capture_display(max_edge=128)
    native.filt.initWithDisplay_excludingApplications_exceptingWindows_.assert_called_once_with(
        primary, [], []
    )
    assert image.window is None and image.bounds == Rect(0, 0, 1000, 500)
    assert image.image.size == (128, 64) and image.scale_x == image.scale_y == 0.128


def test_primary_display_missing_never_captures_another_monitor(native):
    native.content.displays.return_value = [NS(displayID=lambda: 22)]
    with pytest.raises(capture.CaptureError):
        native.source.capture_display()
    native.take.assert_not_called()


def window_ref(*, pid=WIN.pid, wid=WIN.window_id):
    return NS(
        windowID=lambda: wid,
        owningApplication=lambda: NS(processID=lambda: pid),
        frame=lambda: frame(Rect(-60, 25, 320, 160)),
        title=lambda: "Current document",
        isOnScreen=lambda: True,
    )


def test_window_capture_filters_exact_id_and_refreshes_geometry(native):
    target = window_ref()
    native.content.windows.return_value = [window_ref(wid=33), target]
    result = native.source.capture_window(WIN, max_edge=160)
    native.filt.initWithDesktopIndependentWindow_.assert_called_once_with(target)
    assert result.window == replace(WIN, title="Current document", bounds=Rect(-60, 25, 320, 160))
    assert result.bounds == result.window.bounds and result.image.size == (160, 80)
    assert result.scale_x == result.scale_y == 0.5
    assert result.image.getpixel((159, 79)) == (180, 21, 9)


@pytest.mark.parametrize("other", [window_ref(wid=35), window_ref(pid=91)])
def test_missing_or_reused_id_never_falls_back_to_visible_display(native, other):
    native.content.windows.return_value = [other]
    with pytest.raises(capture.CaptureError):
        native.source.capture_window(WIN)
    native.take.assert_not_called()


@pytest.mark.parametrize("display", [True, False])
@pytest.mark.parametrize("failure", ["locked_in_flight", "screenshot_failed"])
def test_capture_drops_unavailable_or_locked_frames_before_decoding(native, display, failure):
    native.content.windows.return_value = [window_ref()]
    decode = Mock()
    native.q.CGDataProviderCopyData = decode

    def respond(filt, cfg, callback):
        if failure == "locked_in_flight":
            native.state["CGSSessionScreenIsLocked"] = True
            callback(object(), None)
        else:
            callback(None, "denied")

    native.take.side_effect = respond
    with pytest.raises(capture.CaptureError, match="locked|screenshot failed"):
        if display:
            native.source.capture_display()
        else:
            native.source.capture_window(WIN)
    decode.assert_not_called()


def test_unavailable_capture_service_has_bounded_failure(native):
    native.sck.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_.side_effect = (
        lambda a, b, callback: callback(None, "no permission")
    )
    with pytest.raises(capture.ScreenRecordingPermissionError, match="Screen Recording"):
        native.source.capture_window(WIN)
    with pytest.raises(capture.CaptureError, match="timed out"):
        capture._wait_completion(lambda callback: None, timeout=0.001)
    native.take.assert_not_called()


@pytest.mark.parametrize("display", [False, True])
def test_denied_screen_recording_preflight_blocks_without_invoking_screencapturekit(native, display):
    native.q.CGPreflightScreenCaptureAccess = lambda: False
    with pytest.raises(capture.ScreenRecordingPermissionError, match="Screen Recording"):
        if display:
            native.source.capture_display()
        else:
            native.source.capture_window(WIN)
    native.sck.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_.assert_not_called()
    native.take.assert_not_called()


def test_screencapturekit_declined_error_classified_as_screen_recording_permission(native):
    declined = NS(code=lambda: -3801)
    native.sck.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_.side_effect = (
        lambda a, b, callback: callback(None, declined)
    )
    with pytest.raises(capture.ScreenRecordingPermissionError, match="Screen Recording"):
        native.source.capture_window(WIN)
    native.take.assert_not_called()


def test_visible_window_discovery_drops_panels_and_respects_only_exact_numeric_ids(native):
    lookup = native.appkit.NSRunningApplication.runningApplicationWithProcessIdentifier_
    lookup.return_value.bundleIdentifier.return_value = WIN.bundle_id
    native.appkit.NSWorkspace.sharedWorkspace.return_value.frontmostApplication.return_value.localizedName.return_value = "Editor"
    native.q.kCGWindowListOptionOnScreenOnly = 1
    native.q.kCGWindowListExcludeDesktopElements = 2
    native.q.kCGNullWindowID = 0

    def row(w):
        r = w.bounds
        return dict(
            kCGWindowLayer=w.layer,
            kCGWindowNumber=w.window_id,
            kCGWindowOwnerPID=w.pid,
            kCGWindowOwnerName=w.app_name,
            kCGWindowName=w.title,
            kCGWindowBounds=dict(X=r.x, Y=r.y, Width=r.w, Height=r.h),
        )

    small = replace(WIN, window_id=11, title="44", bounds=Rect(10, 20, 90, 120))
    live = [
        replace(WIN, window_id=10, layer=5),
        replace(WIN, bounds=Rect(0, 0, 25, 25)),
        replace(WIN, window_id=15, app_name="Dock", title=""),
        small,
        WIN,
    ]
    native.q.CGWindowListCopyWindowInfo = lambda *_: list(map(row, live))
    assert native.source.list_windows() == [small, WIN]
    lookup.assert_called_once_with(WIN.pid)
    assert native.source.frontmost_app_name() == "Editor"
    assert native.source.find_window("11") == small
    assert native.source.find_window("44") is None
    assert native.source.find_window("Reader") == native.source.find_window("libr") == WIN
    assert native.source.find_window("missing") is None
    live.clear()
    assert native.source.find_window("9") is None


def test_missing_native_access_never_invents_a_target(native, monkeypatch):
    for name in ("Quartz", "AppKit", "ApplicationServices"):
        monkeypatch.setitem(sys.modules, name, None)
    assert not capture.screen_recording_granted() and not native.source.frontmost_app_name()
    assert not ax.collect_window_candidates(WIN) and not ax.read_window_texts(WIN)
    assert not ax.press_candidate(BUTTON, allow_mouse_fallback=True)[0]


def test_source_merges_ocr_with_native_control_without_losing_its_handle(native, monkeypatch):
    def element(role, bounds, title="", **kw):
        rect = frame(bounds)
        return dict(AXRole=role, AXPosition=rect.origin, AXSize=rect.size, AXTitle=title, **kw)

    button = element("AXButton", BOX, AXEnabled=True)
    text = element("AXStaticText", BOX, "Visible heading")
    root = element("AXWindow", WIN.bounds, WIN.title, AXChildren=[button, text, text])
    native.ax.AXUIElementCreateApplication = Mock(return_value={"AXWindows": [root]})
    native.ax.AXUIElementGetPid = lambda *_: (0, WIN.pid)
    native.ax.kAXValueCGPointType = 1
    native.ax.kAXValueCGSizeType = 2
    native.ax.AXValueGetValue = lambda value, *_: (True, value)
    native.ax.AXUIElementCopyActionNames = lambda *_: (0, [])
    native.ax.AXUIElementSetAttributeValue.side_effect = RuntimeError("AX enhancement unavailable")
    ocr = replace(BUTTON, ax_ref=None, source="ocr", role="OCRText")
    vision = Mock(return_value=[ocr])
    monkeypatch.setattr(adapter, "extract_ocr_candidates", vision)
    image = NS(window=WIN)
    initial, _, cost = native.source.collect_candidates(image, use_ocr=False)
    assert len(initial) == 1 and initial[0].ax_ref is button and not initial[0].label and cost == 0
    vision.assert_not_called()
    merged, _, _ = native.source.collect_candidates(image)
    assert len(merged) == 1 and merged[0].ax_ref is button
    assert (merged[0].source, merged[0].label, merged[0].local_rect) == ("merged", "Preview", LOCAL)
    assert ax.read_window_texts(WIN) == ["Library", "Visible heading"]
    native.ax.AXUIElementCreateApplication.reset_mock()
    only, _, _ = native.source.collect_candidates(NS(window=None))
    assert only == [ocr]
    native.ax.AXUIElementCreateApplication.assert_not_called()


def test_emergency_stop_between_edit_and_confirm_also_blocks_future_input(native):
    actuator = adapter.MacActionActuator(retained_only=True)

    def write(*_):
        actuator.emergency_stop()
        return 0

    native.ax.AXUIElementSetAttributeValue.side_effect = write
    field = replace(BUTTON, role="SearchField")
    assert actuator.type_text(field, "first", submit=True) == (False, "ax_value_set_but_confirm_cancelled")
    assert not actuator.type_text(field, "second")[0]
    assert not actuator.click(BUTTON, allow_mouse_fallback=True)[0]
    native.ax.AXUIElementSetAttributeValue.assert_called_once_with(field.ax_ref, "AXValue", "first")
    native.ax.AXUIElementPerformAction.assert_not_called()
    native.q.CGEventPost.assert_not_called()


@pytest.mark.parametrize("field", [replace(BUTTON, is_secure=True), replace(BUTTON, ax_ref=None)])
def test_sensitive_or_missing_text_target_never_falls_back_to_typing(native, field):
    assert not adapter.MacActionActuator().type_text(field, "local", submit=True)[0]
    native.ax.AXUIElementSetAttributeValue.assert_not_called()
    native.ax.AXUIElementPerformAction.assert_not_called()


def test_retained_click_error_cannot_fall_through_to_another_window(native):
    button = replace(BUTTON, ax_ref={"AXEnabled": True})
    native.ax.AXUIElementPerformAction.side_effect = RuntimeError("vanished")
    result = adapter.MacActionActuator(retained_only=True).click(button, allow_mouse_fallback=True)
    assert not result[0]
    native.ax.AXUIElementPerformAction.assert_called_once_with(button.ax_ref, "AXPress")
    native.ax.AXUIElementCreateSystemWide.assert_not_called()
    native.q.CGEventPost.assert_not_called()


@pytest.mark.parametrize("cancel", [False, True])
def test_legacy_point_lookup_obeys_cancellation_while_climbing_parents(native, cancel):
    parent = {"AXRole": "AXButton"}
    child = {"AXParent": parent}
    native.ax.AXUIElementCopyElementAtPosition.return_value = (0, child)
    stopped = False

    def actions(e, _):
        nonlocal stopped
        if e is parent:
            stopped = cancel
            return 0, ["AXPress"]
        return 0, []

    native.ax.AXUIElementCopyActionNames = actions
    ok, _ = ax.press_candidate(replace(BUTTON, ax_ref=None), cancelled=lambda: stopped)
    assert ok is not cancel
    assert native.ax.AXUIElementPerformAction.call_count == int(not cancel)
    native.q.CGEventPost.assert_not_called()
