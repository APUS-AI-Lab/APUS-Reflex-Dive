"""Task lifetime, window binding and safety regressions."""

import sys
import threading
from dataclasses import replace
from unittest.mock import Mock

import pytest

from reflexdive.config import Config
from reflexdive.core.privacy import evaluate_app_policy
from reflexdive.mac import ax, capture
from reflexdive.types import Candidate, Rect, WindowInfo

W = WindowInfo(42, 5, "Text", "com.test", "Preview", Rect(10, 20, 500, 400))
BOX = Rect(0, 0, 50, 30)
FIELD = Candidate("c0", 0, "Search", "SearchField", "ax", BOX, BOX, 50, 50, object())


def test_vanished_numeric_id_cannot_become_a_title(monkeypatch):
    monkeypatch.setattr(capture, "list_windows", lambda **kw: [replace(W, window_id=43, title="42")])
    assert capture.find_window("42") is None


def test_custom_allow_does_not_weaken_stricter_different_match():
    assert not evaluate_app_policy(replace(W, title="1Password"), {"com.test": "allow"}).capture_allowed


def test_axconfirm_failure_not_success(monkeypatch):
    monkeypatch.setattr(ax, "desktop_available", lambda: True)
    services = Mock()
    services.AXUIElementSetAttributeValue.return_value = 0
    services.AXUIElementPerformAction.return_value = 1
    monkeypatch.setitem(sys.modules, "ApplicationServices", services)
    ok, _ = ax.set_candidate_text(FIELD, "test", submit=True)
    assert not ok


def test_cancelled_in_flight_rejects_late_dispatch():
    from reflexdive.engine.session import TaskSession, TaskStopped

    s = TaskSession(4)
    started = threading.Event()
    release = threading.Event()
    output = []

    def worker():
        started.set()
        release.wait(2)
        with pytest.raises(TaskStopped):
            with s.dispatch():
                output.append(True)

    t = threading.Thread(target=worker)
    t.start()
    assert started.wait(1)
    s.cancel()
    s.cancel()
    release.set()
    t.join(2)
    assert not output and not t.is_alive()
    assert s.snapshot()["status"] == "cancelled"
    assert s.snapshot()["revision"] == 2
    s.finish("completed", "late")
    assert s.snapshot()["status"] == "cancelled"


def test_stopping_wakes_a_wait():
    from reflexdive.engine.session import TaskSession, TaskStopped

    s = TaskSession(4)
    s.cancel()
    with pytest.raises(TaskStopped):
        s.wait(60)


def test_budget_persists_across_explicit_resume_and_rejects_replay():
    from reflexdive.engine.session import TaskSession, TaskStopped

    s = TaskSession(2)
    s.bind(W)
    s.next_turn()
    s.finish("paused", "test")
    other = s.resume()
    assert s.cancelled() and other.revision == 2 and other.turns == 1
    assert other.task_id == s.task_id
    other.next_turn()
    with pytest.raises(TaskStopped, match="budget"):
        other.next_turn()
    other.finish("paused", "retry")
    with pytest.raises(ValueError):
        other.resume()


def test_unknown_outcome_cannot_be_resumed():
    from reflexdive.engine.session import TaskSession

    s = TaskSession(4)
    s.pending = True
    s.finish("paused", "uncertain")
    with pytest.raises(ValueError):
        s.resume()


@pytest.mark.parametrize("n", [0, -1, True, 17, 4.0, "4"])
def test_bad_budgets(n):
    from reflexdive.engine.session import TaskSession

    with pytest.raises(ValueError):
        TaskSession(n)


def test_identity_and_local_only():
    from reflexdive.engine.session import TaskSession, TaskStopped

    s = TaskSession(4)
    cfg = Config(privacy_policies={"com.test": "exclude"})
    with pytest.raises(TaskStopped):
        s.authorize(W, cfg)
    cfg = Config(privacy_policies={"com.test": "local_only"})
    with pytest.raises(TaskStopped):
        s.authorize(W, cfg)
    cfg = replace(cfg, backend="mlx", mlx_mode="inprocess", planner_provider="codex")
    s.authorize(W, cfg)
    with pytest.raises(TaskStopped):
        s.authorize(W, cfg, planning=True)
    with pytest.raises(TaskStopped):
        s.authorize(replace(W, pid=80), cfg)
    with pytest.raises(TaskStopped):
        s.authorize(W, replace(cfg, privacy_policies={"com.test": "read_only"}), write=True)


def test_stop_also_revokes_paused_checkpoint():
    from reflexdive.engine.session import TaskSession

    s = TaskSession()
    s.cancel(pause=True)
    assert s.snapshot()["can_resume"]
    s.cancel()
    assert s.status == "cancelled" and not s.snapshot()["can_resume"]
    with pytest.raises(ValueError):
        s.resume()


def test_emergency_during_request_invalid_even_when_latch_released():
    from reflexdive.engine.loop import default_event_bus
    from reflexdive.engine.session import TaskSession, TaskStopped

    s = TaskSession()
    brake = default_event_bus().brake
    brake.engage()
    brake.release()
    with pytest.raises(TaskStopped):
        with s.dispatch():
            pass
    assert not TaskSession().cancelled()


def test_resumption_is_single_use_and_finished_session_cannot_dispatch():
    from reflexdive.engine.session import TaskSession, TaskStopped

    s = TaskSession()
    s.finish("paused", "offline")
    with pytest.raises(TaskStopped):
        with s.dispatch():
            pass
    s.resume()
    with pytest.raises(ValueError):
        s.resume()


def test_local_only_persists_after_title_changes_and_resume():
    from reflexdive.engine.session import TaskSession, TaskStopped

    s = TaskSession()
    cfg = Config(backend="mlx", mlx_mode="inprocess")
    s.authorize(replace(W, title="my bank"), cfg)
    with pytest.raises(TaskStopped):
        s.authorize(W, cfg, planning=True)
    s.finish("paused", "test")
    with pytest.raises(TaskStopped):
        s.resume().authorize(W, Config())


@pytest.mark.parametrize("resume", [True, False])
def test_observing_read_only_cannot_gain_input_permission_by_changing_title(resume):
    from reflexdive.engine.session import TaskSession, TaskStopped

    s = TaskSession()
    cfg = Config(backend="mlx", mlx_mode="inprocess", privacy_policies={"No actions": "read_only"})
    s.authorize(replace(W, title="No actions"), cfg)
    if resume:
        s.finish("paused", "recheck")
        s = s.resume()
    s.authorize(W, cfg)
    with pytest.raises(TaskStopped, match="read-only"):
        s.authorize(W, cfg, write=True)
