"""macOS lock is a separate signal from TCC permission."""

import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from reflexdive.mac import ax, capture, stream
from reflexdive.types import Candidate, Rect, WindowInfo

WIN = WindowInfo(9, 22, "Library", "org.example", "Demo", Rect(12, 13, 320, 250))
FIELD = Candidate("c0", 0, "Search", "SearchField", "ax", WIN.bounds, WIN.bounds, 20, 20, object())


@pytest.fixture
def desktop(monkeypatch):
    q = SimpleNamespace(
        CGSessionCopyCurrentDictionary=Mock(return_value={"CGSSessionScreenIsLocked": True}),
        CGPreflightScreenCaptureAccess=lambda: True,
        CGWindowListCopyWindowInfo=Mock(return_value=[]),
        kCGWindowListOptionOnScreenOnly=1,
        kCGWindowListExcludeDesktopElements=2,
        kCGNullWindowID=0,
        kCGWindowListOptionIncludingWindow=4,
    )
    monkeypatch.setitem(sys.modules, "Quartz", q)
    monkeypatch.setitem(sys.modules, "AppKit", Mock())
    monkeypatch.setitem(sys.modules, "ScreenCaptureKit", Mock())
    return q


@pytest.mark.parametrize(
    "info", [None, {}, {"CGSSessionScreenIsLocked": True}, {"kCGSessionOnConsoleKey": False}]
)
def test_lock_or_unknown_session_does_not_enumerate_private_windows(desktop, info):
    desktop.CGSessionCopyCurrentDictionary.return_value = info
    assert capture.list_windows() == []
    desktop.CGWindowListCopyWindowInfo.assert_not_called()


def test_console_unlocked(desktop):
    desktop.CGSessionCopyCurrentDictionary.return_value = {"kCGSessionOnConsoleKey": True}
    assert capture.desktop_available()


def test_lock_probe_error_stops_actions(desktop):
    desktop.CGSessionCopyCurrentDictionary.side_effect = RuntimeError("unavailable")
    assert not capture.desktop_available()


def test_no_screenshot_or_stream_while_locked(desktop, monkeypatch):
    source = Mock(side_effect=AssertionError("capture requested"))
    monkeypatch.setattr(capture, "_get_shareable_content", source)
    monkeypatch.setattr(capture, "primary_display_bounds", source)
    for call in (lambda: capture.capture_window(WIN), capture.capture_display, lambda: stream._live(WIN)):
        with pytest.raises(capture.CaptureError, match="locked"):
            call()
    assert not source.called


def test_no_ax_dispatch_after_lock_even_if_permission_remains(desktop, monkeypatch):
    services = Mock()
    services.AXUIElementPerformAction.return_value = 0
    services.AXUIElementSetAttributeValue.return_value = 0
    monkeypatch.setitem(sys.modules, "ApplicationServices", services)
    assert not ax.press_candidate(FIELD)[0]
    assert not ax.set_candidate_text(FIELD, "query")[0]
    assert not services.AXUIElementPerformAction.called
    assert not services.AXUIElementSetAttributeValue.called
