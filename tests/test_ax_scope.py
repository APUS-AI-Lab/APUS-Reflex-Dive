"""AX scope regressions using a local tree, with no desktop or input access."""

import sys
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from reflexdive.mac import ax
from reflexdive.types import Candidate, Rect, WindowInfo

WIN = WindowInfo(17, 251, "Reader", "test.reader", "Library", Rect(50, 30, 600, 450))
VIEW = Rect(90, 80, 500, 300)
BOX = Rect(130, 120, 90, 40)
FIELD = Candidate("c0", 0, "Search", "SearchField", "ax", BOX, BOX, 20, 40, object())


def node(role, rect=BOX, label="", children=(), **attrs):
    return SimpleNamespace(
        rect=rect, props={"AXRole": role, "AXTitle": label, "AXChildren": list(children), **attrs}
    )


@pytest.fixture
def tree(monkeypatch):
    monkeypatch.setattr(ax, "desktop_available", lambda: True)
    root = node("AXWindow", WIN.bounds, WIN.title)
    app = node("AXApplication", AXWindows=[root])
    services = SimpleNamespace(
        AXIsProcessTrusted=lambda: True,
        AXUIElementCreateApplication=Mock(return_value=app),
        AXUIElementCopyAttributeValue=lambda e, k, _: (0, e.props.get(k)),
        AXUIElementCopyActionNames=lambda *_: (0, []),
        AXUIElementGetPid=Mock(return_value=(0, WIN.pid)),
        AXUIElementSetAttributeValue=Mock(return_value=0),
        AXUIElementPerformAction=Mock(return_value=0),
    )
    monkeypatch.setitem(sys.modules, "ApplicationServices", services)
    monkeypatch.setattr(ax, "_ax_rect", lambda _, e: e.rect)
    return SimpleNamespace(root=root, app=app, windows=app.props["AXWindows"], api=services)


@pytest.mark.parametrize(
    "fault",
    ["missing_bounds", "closest", "title", "wrong_pid", "unknown_pid", "hidden", "duplicate", "minimized"],
)
def test_ax_match_rejects_missing_ambiguous_and_replaced_windows(tree, fault):
    w = WIN
    if fault == "missing_bounds":
        tree.root.rect = None
    if fault == "closest":
        tree.root.rect = replace(WIN.bounds, x=WIN.bounds.x + 1)
    if fault == "title":
        tree.root.props["AXTitle"] = "Other document"
    if fault == "wrong_pid":
        tree.api.AXUIElementGetPid.return_value = (0, 41)
    if fault == "unknown_pid":
        tree.api.AXUIElementGetPid.return_value = (-25202, WIN.pid)
    if fault == "hidden":
        w = replace(WIN, on_screen=False)
    if fault == "duplicate":
        tree.windows.append(node("AXWindow", WIN.bounds, WIN.title))
    if fault == "minimized":
        tree.root.props["AXMinimized"] = True
    tree.root.props["AXChildren"] = [node("AXButton", label="Submit")]
    assert ax._find_ax_window(tree.api, w) is None
    assert not ax.collect_window_candidates(w)
    assert not ax.read_window_texts(w)


def test_ax_title_disambiguates_identical_bounds_but_never_overrides_geometry(tree):
    tree.windows.insert(0, node("AXWindow", WIN.bounds, "Other document"))
    tree.windows.insert(0, node("AXWindow", replace(WIN.bounds, x=WIN.bounds.x + 1), WIN.title))
    assert ax._find_ax_window(tree.api, WIN) is tree.root
    tree.api.AXUIElementCreateApplication.assert_called_once_with(WIN.pid)


def test_untitled_window_requires_unique_exact_match(tree):
    w = replace(WIN, title="")
    tree.root.props["AXTitle"] = ""
    assert ax._find_ax_window(tree.api, w) is tree.root
    tree.windows.append(node("AXWindow", WIN.bounds, "Another"))
    assert ax._find_ax_window(tree.api, w) is None


@pytest.mark.parametrize("role", ["AXScrollArea", "AXWebArea"])
def test_descendants_clipped_to_scroll_view_and_partial_rows_excluded(tree, role):
    visible = node("AXButton", BOX, "Open")
    hidden = node("AXButton", replace(BOX, y=410), "Invisible")
    partial = node("AXButton", replace(BOX, y=355), "Partial")
    horizontal = node("AXButton", replace(BOX, x=78), "Partial left")
    document = node("AXGroup", Rect(90, 80, 500, 1100), children=[partial, horizontal, hidden, visible])
    tree.root.props["AXChildren"] = [node(role, VIEW, children=[document])]
    controls = ax.collect_window_candidates(WIN, max_candidates=1)
    assert [c.label for c in controls] == ["Open"]
    assert controls[0].global_rect == BOX
    assert controls[0].local_rect == Rect(80, 90, BOX.w, BOX.h)
    assert controls[0].ax_ref is visible


def test_effective_viewport_intersects_all_ancestors_without_affecting_siblings(tree):
    visible = node("AXButton", BOX, "Exact")
    off_outer = node("AXButton", replace(BOX, y=405), "Outside outer")
    off_inner = node("AXButton", replace(BOX, x=410), "Outside inner")
    inner = node("AXScrollArea", Rect(120, 100, 170, 350), children=[off_outer, off_inner, visible])
    sibling = node("AXButton", replace(BOX, x=375, y=400), "Toolbar")
    tree.root.props["AXChildren"] = [node("AXScrollArea", VIEW, children=[inner]), sibling]
    assert {c.label for c in ax.collect_window_candidates(WIN)} == {"Exact", "Toolbar"}


@pytest.mark.parametrize("rect", [None, Rect(20, 600, 250, 300)])
def test_unknown_or_invisible_scroll_viewport_hides_children(tree, rect):
    button = node("AXButton", BOX, "Offscreen")
    tree.root.props["AXChildren"] = [node("AXScrollArea", rect, children=[button])]
    assert ax.collect_window_candidates(WIN) == []


def test_authoritative_visible_children_excludes_hidden_items_even_when_empty(tree):
    button = node("AXButton", BOX, "Stale")
    scroll = node("AXScrollArea", VIEW, children=[button], AXVisibleChildren=[])
    tree.root.props["AXChildren"] = [scroll]
    assert not ax.collect_window_candidates(WIN)
    scroll.props["AXVisibleChildren"] = [node("AXButton", BOX, "Live")]
    assert [c.label for c in ax.collect_window_candidates(WIN)] == ["Live"]


def test_hidden_group_does_not_leak_children_but_unbounded_wrappers_are_supported(tree):
    hidden = node("AXGroup", None, children=[node("AXButton", BOX, "Stale")], AXHidden=True)
    visible = node("AXGroup", None, children=[node("AXButton", replace(BOX, x=340), "Shown")])
    tree.root.props["AXChildren"] = [hidden, visible]
    assert [c.label for c in ax.collect_window_candidates(WIN)] == ["Shown"]


def test_cancel_before_setting_value_never_dispatches(tree):
    assert ax.set_candidate_text(FIELD, "hello", submit=True, cancelled=lambda: True) == (False, "cancelled")
    tree.api.AXUIElementSetAttributeValue.assert_not_called()
    tree.api.AXUIElementPerformAction.assert_not_called()


def test_cancel_between_value_and_confirm_reports_partial_write(tree):
    wrote = tree.api.AXUIElementSetAttributeValue
    result = ax.set_candidate_text(FIELD, "hello", submit=True, cancelled=lambda: wrote.called)
    assert result == (False, "ax_value_set_but_confirm_cancelled")
    wrote.assert_called_once_with(FIELD.ax_ref, "AXValue", "hello")
    tree.api.AXUIElementPerformAction.assert_not_called()


def test_confirm_failure_and_legacy_calls_keep_existing_semantics(tree):
    assert ax.set_candidate_text(FIELD, "hello") == (True, "ax_set_value_background")
    tree.api.AXUIElementPerformAction.assert_not_called()
    assert ax.set_candidate_text(FIELD, "hello", submit=True) == (True, "ax_set_value_background")
    tree.api.AXUIElementPerformAction.assert_called_once_with(FIELD.ax_ref, "AXConfirm")
    tree.api.AXUIElementPerformAction.return_value = -25205
    assert ax.set_candidate_text(FIELD, "hello", submit=True) == (
        False,
        "ax_value_set_but_confirm_failed_-25205",
    )


def test_unavailable_ax_pid_does_not_fall_back_to_nearest_window(tree):
    tree.api.AXUIElementGetPid.side_effect = RuntimeError("window no longer exists")
    assert ax._find_ax_window(tree.api, WIN) is None


def test_nonfinite_scroll_geometry_does_not_expand_to_full_window(tree):
    view = node("AXScrollArea", replace(VIEW, y=float("nan")), children=[node("AXButton", BOX, "Stale")])
    tree.root.props["AXChildren"] = [view]
    assert not ax.collect_window_candidates(WIN)


def test_visible_labeled_rows_and_interactive_priority_remain_compatible(tree):
    tree.root.props["AXChildren"] = [
        node("AXRow", replace(BOX, x=260), "Reports"),
        node("AXButton", BOX, "Preview"),
        node("AXButton", BOX, "Duplicate"),
        node("AXSecureTextField", replace(BOX, y=230), "Passcode"),
    ]
    candidates = ax.collect_window_candidates(WIN)
    assert [(c.cid, c.label) for c in candidates] == [
        ("c0", "Preview"),
        ("c1", "Passcode"),
        ("c2", "Reports"),
    ]
    assert candidates[1].is_secure


def test_unexpected_confirm_error_remembers_value_was_written_without_leaking_input(tree):
    tree.api.AXUIElementPerformAction.side_effect = RuntimeError("private input")
    ok, reason = ax.set_candidate_text(FIELD, "private input", submit=True)
    assert not ok and reason.startswith("ax_value_set_but_confirm_failed")
    assert "private input" not in reason


def test_text_write_error_never_attempts_confirmation(tree):
    tree.api.AXUIElementSetAttributeValue.return_value = -25205
    assert ax.set_candidate_text(FIELD, "hello", submit=True) == (False, "ax_set_value_error_-25205")
    tree.api.AXUIElementPerformAction.assert_not_called()


def test_background_cancel_during_ax_enabled_prevents_late_press(tree):
    """Exercise the production call chain, with cancellation from another thread."""
    from threading import Thread

    from reflexdive.client.planner import PlannedAction
    from reflexdive.config import Config
    from reflexdive.engine.session import TaskSession, TaskStopped
    from reflexdive.recipes.dual_brain import _Drive

    session = TaskSession()
    session.bind(WIN)
    cancelling = Thread(target=session.cancel)
    ref = node("AXButton", BOX, "Preview", AXEnabled=True, AXWindow=tree.root)
    button = replace(FIELD, role="Button", label="Preview", ax_ref=ref)
    original = tree.api.AXUIElementCopyAttributeValue

    def read(element, name, out):
        if element is ref and name == "AXEnabled" and cancelling.ident is None:
            cancelling.start()
            # cancel() signals first, then waits for the current dispatch to unwind.
            assert session._stop.wait(2)
        return original(element, name, out)

    tree.api.AXUIElementCopyAttributeValue = read
    drive = _Drive(
        Mock(),
        Config(),
        "Click Preview",
        session,
        allow_mouse=False,
        foreground=False,
        dry_run=False,
        log=lambda _: None,
    )
    try:
        with session.dispatch():
            drive.apply(WIN, button, PlannedAction("click", button.cid), 0.01)
    except TaskStopped as stopped:
        assert stopped.status == "cancelled"
    finally:
        if cancelling.ident is not None:
            cancelling.join(timeout=2)
    assert session.cancelled() and not cancelling.is_alive()
    tree.api.AXUIElementPerformAction.assert_not_called()
