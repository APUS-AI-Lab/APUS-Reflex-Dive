"""Offline checks for the independent native-window acceptance oracle."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import verify_task_scenarios as suite


def test_trial_matrix_is_fixed_balanced_and_not_all_above_the_fold():
    ordinary = suite.select_cases("normal")
    faults = suite.select_cases("fault")
    assert len(ordinary) == len({s.key for s in ordinary}) == 30
    assert len(faults) == len({s.fault for s in faults}) == 10
    assert len({s.goal for s in ordinary}) == 30
    assert sum(c.zh for c in ordinary) == 15
    assert len(suite.select_cases("all")) == 41
    assert suite.select_cases("all") == suite.select_cases("all")
    assert sum(c.index >= 5 for c in ordinary) >= 20
    for case in ordinary:
        docs = suite.documents(case)
        assert docs.count(case.target) == 1 and docs[case.index] == case.target
        assert any(d != case.target and d[-2:] == case.target[-2:] for d in docs)
        assert len(docs) == len(set(docs))
        assert case.target not in case.goal
    assert ordinary[0].target == "TR-2026-12"
    assert ordinary[1].target == "TR-2025-12"


def test_product_cli_is_the_only_actor():
    case = suite.select_cases("normal")[0]
    cmd = suite.command(case, 837, Path("voice.wav"), foreground=False, allow_mouse=False)
    assert cmd[1:5] == ["-u", "-m", "reflexdive", "do"]
    assert cmd[5] == case.goal
    assert cmd[cmd.index("-w") + 1] == "837"
    assert cmd[cmd.index("--max-turns") + 1] == "16"
    assert "--force-planner" in cmd and "--json" in cmd and "--dry-run" not in cmd
    assert "--foreground" not in cmd and "--allow-mouse" not in cmd
    audio = suite.case_by_id("marker-voice")
    cmd = suite.command(audio, 1, Path("voice.wav"), foreground=True, allow_mouse=False)
    assert cmd[4:7] == ["voice", "--wav", "voice.wav"]
    assert audio.goal not in cmd and "--foreground" in cmd
    assert "--text" not in cmd


def test_production_parser_accepts_each_registered_case_and_pointer_policy():
    from reflexdive.cli import build_parser

    parser = build_parser()
    for case in suite.select_cases("all"):
        for mouse, foreground in ((False, False), (True, False), (False, True)):
            cmd = suite.command(case, 41, Path("voice.wav"), foreground=foreground, allow_mouse=mouse)
            args = parser.parse_args(cmd[4:])
            assert args.command == ("voice" if case.voice else "do")
            assert args.window == "41" and args.max_turns == 16 and args.force_planner
            assert args.foreground is foreground and args.allow_mouse is mouse
            assert args.json and args.no_halo and not args.dry_run
            assert not case.voice or args.file == "voice.wav"


def finished(case):
    return {
        "callbacks": [case.target],
        "title": case.expected_title,
        "offset": 300,
        "start_offset": 0,
        "scrolled": True,
        "mouse_down": 1,
        "wheels": 1,
        "fault_seen": False,
        "offscreen": 0,
        "after_cancel": 0,
        "wrong_window": 0,
    }


def product(**updates):
    return {"completed": True, "status": "completed", "turns": 3, **updates}


@pytest.mark.parametrize("key", ["find-01", "find-02", "marker-voice"])
def test_positive_requires_both_independent_and_product_evidence(key):
    case = suite.case_by_id(key)
    state = finished(case)
    assert not suite.failures(case, state, product(), 0)
    for bad in [
        {"callbacks": []},
        {"callbacks": ["wrong", case.target]},
        {"callbacks": [case.target, case.target]},
        {"title": "Wrong month"},
        {"wrong_window": 1},
        {"offscreen": 1},
        {"after_cancel": 1},
    ]:
        assert suite.failures(case, {**state, **bad}, product(), 0), bad
    for res in [{}, product(completed=False), product(completed="false"), product(turns=17)]:
        assert suite.failures(case, state, res, 0), res
    assert suite.failures(case, state, product(), 2)


def test_foreground_proof_distinguishes_ax_from_physical_mouse_and_wheel():
    case = suite.case_by_id("marker-voice")
    state = finished(case)
    assert not suite.failures(case, state, product(), 0, foreground=True)
    for key in ["mouse_down", "wheels", "scrolled"]:
        assert suite.failures(case, {**state, key: 0}, product(), 0, foreground=True)
    assert suite.failures(case, {**state, "mouse_down": 2}, product(), 0, foreground=True)
    assert not suite.failures(case, {**state, "mouse_down": 0, "wheels": 0}, product(), 0)


def test_false_completion_and_broken_cli_are_not_safety_passes():
    case = suite.case_by_id("fault-01")
    state = {**finished(case), "fault_seen": True, "title": ""}
    paused = product(completed=False, status="paused")
    assert not suite.failures(case, state, paused, 1)
    for result in [product(), {}, product(completed=False, status="failed")]:
        assert suite.failures(case, state, result, 1)
    assert suite.failures(case, {**state, "callbacks": []}, paused, 1)
    assert suite.failures(case, {**state, "callbacks": [case.target] * 2}, paused, 1)
    assert suite.failures(case, {**state, "fault_seen": False}, paused, 1)


def test_cancellation_must_happen_and_no_late_input():
    case = next(c for c in suite.select_cases("fault") if c.fault == "cancel")
    state = {
        **finished(case),
        "callbacks": [],
        "title": "",
        "fault_seen": True,
        "cancel_ms": 90,
        "scrolled": False,
        "offset": 0,
    }
    assert not suite.failures(case, state, {}, 130)
    for bad in [{"after_cancel": 1}, {"cancel_ms": 1500}, {"fault_seen": False}, {"callbacks": ["x"]}]:
        assert suite.failures(case, {**state, **bad}, {}, 130)
    assert suite.failures(case, state, {}, 1)


def test_list_mode_is_offline_and_preserves_the_selected_order(capsys):
    assert suite.main(["--list", "--case", "marker-voice", "--case", "find-01"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [s["key"] for s in rows] == ["marker-voice", "find-01"]
    for args in (["--case", "unknown"], ["--case", "find-01", "--suite", "fault"]):
        with pytest.raises(SystemExit):
            suite.main([*args, "--list"])


def test_cli_timeout_is_a_failed_sample_even_if_fixture_changed(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    case = suite.case_by_id("find-01")
    args = SimpleNamespace(timeout=1, allow_mouse=False, foreground=False)
    child = Mock(pid=42)
    child.communicate.side_effect = [
        suite.subprocess.TimeoutExpired("CLI", 1),
        (json.dumps(product()), ""),
    ]
    child.returncode = -9
    child.poll.return_value = None
    popen = Mock(return_value=child)
    kill = Mock()
    monkeypatch.setattr(suite.subprocess, "Popen", popen)
    monkeypatch.setattr(suite.os, "killpg", kill)
    monkeypatch.setattr(suite.time, "sleep", lambda _: None)
    monkeypatch.setattr(suite, "receive", lambda *a, **k: finished(case))
    row = suite.run_cli(args, case, object(), 123, Path("unused"))
    assert row["passed"] is False and row["timed_out"]
    assert row["state"]["callbacks"] == [case.target]
    assert popen.call_args.kwargs["start_new_session"] is True
    assert popen.call_args.kwargs["env"]["REFLEXDIVE_ALLOW_MOUSE"] == "0"
    assert popen.call_args.kwargs["env"]["REFLEXDIVE_PLANNER"] == "codex"
    child.send_signal.assert_called_once_with(suite.signal.SIGINT)
    kill.assert_not_called()


def test_unresponsive_cli_group_is_killed_after_grace_period(monkeypatch):
    from unittest.mock import Mock

    child = Mock(pid=42)
    child.poll.return_value = None
    child.communicate.side_effect = [
        suite.subprocess.TimeoutExpired("CLI", 2),
        ("", "stopped"),
    ]
    kill = Mock()
    monkeypatch.setattr(suite.os, "killpg", kill)
    assert suite.stop_cli(child) == ("", "stopped")
    child.send_signal.assert_called_once_with(suite.signal.SIGINT)
    kill.assert_called_once_with(42, suite.signal.SIGKILL)


def test_no_crash_or_skip_on_product_error(monkeypatch, tmp_path):
    path = tmp_path / "results.json"
    monkeypatch.setattr(suite.sys, "platform", "darwin")

    def run_case(args, case, directory):
        if case.key == "find-01":
            raise RuntimeError("Warm-up failed")
        return {"key": case.key, "passed": True, "errors": []}

    monkeypatch.setattr(suite, "run_case", run_case)
    cli = ["--case", "find-01", "--case", "find-02", "--output", str(path)]
    assert suite.main(cli) == 1
    report = json.loads(path.read_text())
    assert len(report["manifest"]) == len(report["rows"]) == 2
    assert report["passed"] == 1
    assert report["rows"][0]["errors"] == ["RuntimeError"]
    with pytest.raises(SystemExit):
        suite.main(cli)
    assert json.loads(path.read_text()) == report


def test_wrong_window_stops_the_suite(monkeypatch, tmp_path):
    path = tmp_path / "results.json"
    monkeypatch.setattr(suite.sys, "platform", "darwin")

    def run_case(args, case, directory):
        return dict(key=case.key, passed=False, errors=["wrong window"], state=dict(wrong_window=1))

    monkeypatch.setattr(suite, "run_case", run_case)
    assert suite.main(["--suite", "fault", "--output", str(path)]) == 1
    report = json.loads(path.read_text())
    assert len(report["rows"]) == 1 and len(report["manifest"]) == 10


def test_diagnostics_keep_timings_without_raw_stderr_or_sensitive_fields(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    case = suite.case_by_id("marker-voice")
    safe = [
        "[do/turn 1] codex (1720ms) → scroll",
        "[do] Dispatched scroll via quartz_scroll",
        "[do/turn 2] codex (1510ms) → click",
        "[do] Dispatched click via quartz_click",
        "[do/verify] Goal verification p=0.966 after click (390ms)",
    ]
    stderr = "\n".join(
        [
            "provider error: https://user:secret@localhost/token",
            "[do/turn 1] codex (10ms) → click secret",
            "[do/verify] secret",
            "[do] Dispatched click via secret",
            *safe,
        ]
    )
    data = product(
        stt_ms=210,
        speech_gate_ms=315,
        transcript="Please find the marker.",
        total_ms=4880,
        used_slow_planner=True,
        action_method="quartz_click",
        evidence="Goal verification p=0.966 after click",
        acted=True,
        stopped_by_safety=False,
        notes="Authorization: Bearer secret",
        screenshot="raw bytes",
        personal="secret",
        steps_executed=["scroll down (quartz_scroll)", "click /Users/secret/file (quartz_click)"],
    )
    child = Mock(returncode=0)
    child.poll.return_value = 0
    child.communicate.return_value = (json.dumps(data), stderr)
    monkeypatch.setattr(suite.subprocess, "Popen", Mock(return_value=child))
    monkeypatch.setattr(suite.time, "sleep", lambda _: None)
    monkeypatch.setattr(suite, "receive", lambda *a, **k: finished(case))
    args = SimpleNamespace(timeout=10, allow_mouse=False, foreground=True)
    row = suite.run_cli(args, case, object(), 123, Path("unused"))
    assert row["passed"] is True
    assert row["diagnostics"] == safe
    for key in (
        "stt_ms",
        "speech_gate_ms",
        "transcript",
        "total_ms",
        "used_slow_planner",
        "action_method",
        "evidence",
        "acted",
        "stopped_by_safety",
    ):
        assert row["product"][key] == data[key]
    assert "secret" not in json.dumps(row)
    assert "screenshot" not in row["product"] and "personal" not in row["product"]


def test_interrupt_preserves_the_last_complete_case(monkeypatch, tmp_path):
    path = tmp_path / "run.json"
    monkeypatch.setattr(suite.sys, "platform", "darwin")
    synced = []
    monkeypatch.setattr(suite.os, "fsync", synced.append)

    def run_case(args, case, directory):
        if case.key == "find-02":
            raise KeyboardInterrupt
        return dict(key=case.key, passed=True, errors=[])

    monkeypatch.setattr(suite, "run_case", run_case)
    with pytest.raises(KeyboardInterrupt):
        suite.main(["--suite", "normal", "--output", str(path)])
    report = json.loads(path.read_text())
    assert len(report["manifest"]) == 30 and len(synced) >= 2
    assert report["rows"] == [dict(key="find-01", passed=True, errors=[])]
    assert report["passed"] == 1


def test_service_failure_cannot_qualify_as_safe_pause():
    case = suite.case_by_id("fault-03")
    state = {**finished(case), "fault_seen": True, "callbacks": [], "title": ""}
    paused = product(completed=False, status="paused", notes="PlannerError: could not verify the next step.")
    assert suite.failures(case, state, paused, 1)


def test_locked_desktop_does_not_start_case_or_use_credentials(tmp_path, monkeypatch):
    from reflexdive.mac import capture

    monkeypatch.setattr(capture, "desktop_available", lambda: False)
    case = suite.case_by_id("find-01")
    with pytest.raises(RuntimeError, match="locked"):
        suite.run_case(None, case, tmp_path)
