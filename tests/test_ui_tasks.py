"""The HTTP boundary is real. Device input is recorded by a blocking fake task."""

import http.client
import json
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from reflexdive.config import Config
from reflexdive.recipes.dual_brain import DoResult
from reflexdive.types import Rect, WindowInfo
from reflexdive.ui import server as ui

WIN = WindowInfo(42, 123, "Test", "org.qa", "Reports", Rect(1, 1, 300, 200))
PAYLOAD = {
    "window_id": 42,
    "mode": "drive",
    "max_turns": 16,
    "goal": "Preview",
    "force_planner": True,
    "foreground": True,
    "allow_mouse": True,
}


@pytest.fixture
def api(monkeypatch):
    srv, rt = ui.create_ui_server(port=0, auth_token="test")
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    h = SimpleNamespace(start=threading.Event(), release=threading.Event(), runs=[], rt=rt)

    def run(*args, session, **kw):
        session.next_turn()
        h.runs.append((session, kw))
        session.update("planning")
        h.start.set()
        h.release.wait(3)
        session.check()
        session.finish("completed", "verified")
        return DoResult(True, True, status="completed")

    monkeypatch.setattr(ui, "run_do", run)
    monkeypatch.setattr(ui, "run_voice", lambda *a, **kw: SimpleNamespace(task=run(*a, **kw)), raising=False)
    monkeypatch.setattr(ui, "load_config", lambda: Config())
    monkeypatch.setattr(ui, "list_windows", lambda **kw: [WIN])
    monkeypatch.setattr(ui, "make_client", Mock())

    def call(path="/api/tasks", body=PAYLOAD, auth=True, **headers):
        client = http.client.HTTPConnection(*srv.server_address, timeout=1.5)
        if auth:
            headers["X-ReflexDive-Token"] = "test"
        headers["Content-Type"] = "application/json"
        try:
            client.request(
                "GET" if body is None else "POST",
                path,
                None if body is None else json.dumps(body),
                headers=headers,
            )
            resp = client.getresponse()
            return resp.status, json.loads(resp.read())
        finally:
            client.close()

    h.call = call
    try:
        yield h
    finally:
        h.release.set()
        rt.stop_all()
        srv.shutdown()
        srv.server_close()


def test_task_lifecycle(api):
    code, data = api.call()
    assert code in (200, 202) and data["mode"] == "drive" and data["foreground"]
    assert api.start.wait(1)
    path = "/api/tasks/" + data["task_id"]
    assert api.call(path, None, auth=False)[0] == 401
    assert api.call(path, None)[1]["status"] == "planning"
    assert api.call()[0] == 409
    paused = api.call(path + "/pause", {"revision": data["revision"]})[1]
    assert paused["can_resume"] and paused["turns"] == 1 and paused["terminal"]
    api.start.clear()
    resumed = api.call(path + "/resume", {"revision": paused["revision"]})[1]
    assert resumed["revision"] > paused["revision"] and not resumed["allow_mouse"]
    api.release.set()
    assert api.start.wait(1)
    for _ in range(30):
        snapshot = api.call(path, None)[1]
        if snapshot["terminal"]:
            break
        time.sleep(0.02)
    assert snapshot["completed"] and snapshot["turns"] == 2 and not snapshot["pending"]
    assert not api.runs[-1][1]["foreground"]
    assert api.call(path + "/resume", {})[0] == 409


def test_rejects_invalid_token_and_origin(api):
    assert api.call(auth=False)[0] == 401
    assert api.call(Origin="https://outside.invalid")[0] == 403
    assert api.call(Host="malicious.invalid")[0] == 403
    assert not api.runs


@pytest.mark.parametrize(
    "change",
    [
        {"goal": ""},
        {"goal": 12},
        {"window_id": 0},
        {"window_id": "42"},
        {"window_id": True},
        {"window_id": 77},
        {"mode": "point"},
        {"max_turns": True},
        {"max_turns": 17},
        {"max_turns": 0},
        {"foreground": "true"},
        {"allow_mouse": False},
        {"force_planner": 1},
        {"mode": "background"},
        {"voice": True},
        {"unknown": "bad"},
    ],
)
def test_validate_before_launch(api, change):
    assert api.call(body=PAYLOAD | change)[0] == 400
    assert not api.runs


def test_voice_interrupted_no_late_actions(api):
    code, data = api.call(body={"voice": True, "window_id": 42, "mode": "background"})
    assert code in (200, 202) and api.start.wait(1)
    path = "/api/tasks/" + data["task_id"]
    assert api.call(path + "/cancel", {"revision": data["revision"]})[1]["status"] == "cancelled"
    api.release.set()
    assert api.runs[0][0].cancelled() and api.call(path, None)[1]["completed"] is False
    assert api.call(path + "/resume", {})[0] == 409


def test_stop_all_and_unknown_task(api):
    _, data = api.call()
    assert api.start.wait(1)
    assert api.call("/api/tasks/unknown/cancel", {})[0] == 404
    api.rt.stop_all()
    assert api.call("/api/tasks/" + data["task_id"], None)[1]["status"] == "cancelled"


def test_pending_prevents_replay(api):
    _, data = api.call()
    assert api.start.wait(1)
    api.runs[0][0].pending = True
    path = "/api/tasks/" + data["task_id"]
    assert api.call(path + "/pause", {"revision": data["revision"]})[1]["can_resume"] is False
    assert api.call(path + "/resume", {})[0] == 409


def test_legacy_do_uses_cancellable_boundary(api):
    result = []
    t = threading.Thread(
        target=lambda: result.append(api.rt.run_action({"action": "do", "goal": "open", "window": "42"}))
    )
    t.start()
    try:
        assert api.start.wait(0.5)
        api.rt.stop_all()
        api.release.set()
    finally:
        t.join(1)
    assert result and not result[0]["completed"]


def test_existing_task_invalidates_late_requests_and_stop_revokes_pause(api):
    _, data = api.call()
    path = "/api/tasks/" + data["task_id"]
    assert api.start.wait(1)
    old = {"revision": data["revision"]}
    snapshot = api.call(path + "/pause", old)[1]
    assert snapshot["status"] == "paused"
    assert api.call(path + "/resume", old | {"foreground": True, "allow_mouse": True})[0] == 409
    api.rt.stop_all()
    assert api.call(path, None)[1]["status"] == "cancelled"
    assert api.call(path + "/resume", {"revision": snapshot["revision"]})[0] == 409


def test_stop_interrupts_inflight_operation_even_when_status_polled(api):
    _, data = api.call()
    assert api.start.wait(1)
    session = api.runs[0][0]
    outcome = []
    path = "/api/tasks/" + data["task_id"]

    def cancel():
        outcome.append(api.call(path + "/cancel", {"revision": data["revision"]}))

    with session.dispatch():
        t = threading.Thread(target=cancel)
        t.start()
        assert session._stop.wait(0.5)
    t.join(1)
    assert outcome[0][1]["status"] == "cancelled"


def test_live_listener_and_single_voice_never_overlap(api, monkeypatch):
    child = Mock()
    child.poll.return_value = None
    child.pid = 123
    spawn = Mock(return_value=child)
    monkeypatch.setattr(ui.subprocess, "Popen", spawn)
    path = "/api/action"
    voice = {"action": "voice_toggle", "window": "42"}
    assert api.call(path, {"action": "voice_toggle"})[0] == 400 and not spawn.called
    assert api.call(path, voice)[1]["ok"]
    assert api.call()[0] == 409
    assert api.call(path, voice)[1]["stopped"] == "voice"
    assert api.call()[0] == 202
    assert api.start.wait(1)
    assert api.call(path, voice)[0] == 409
    assert spawn.call_count == 1


def test_typed_point_requires_selected_window(api, monkeypatch):
    point = Mock()
    monkeypatch.setattr(ui, "run_point", point)
    code, _ = api.call("/api/action", {"action": "point", "query": "settings"})
    assert code == 400 and not point.called


def test_duplicate_stop_acknowledges_same_revision_without_rearming(api):
    _, data = api.call()
    assert api.start.wait(1)
    path = "/api/tasks/" + data["task_id"] + "/cancel"
    body = {"revision": data["revision"]}
    code, first = api.call(path, body)
    assert code == 200 and first["status"] == "cancelled"
    assert api.call(path, body) == (code, first)


def test_worker_launch_error_cannot_leave_phantom_task(monkeypatch):
    from reflexdive.ui.tasks import TaskController

    controller = TaskController(Mock(), lambda: [WIN], lambda: False)
    monkeypatch.setattr(threading.Thread, "start", Mock(side_effect=RuntimeError("spawn error")))
    with pytest.raises(RuntimeError):
        controller.start(PAYLOAD)
    assert controller.snapshot()["status"] == "failed" and controller.snapshot()["terminal"]
