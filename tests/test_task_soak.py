"""Test real-run scoring without starting a window or sending any requests."""

from types import SimpleNamespace

import pytest

from scripts.verify_task_soak import (
    Phase,
    check_owner,
    extract_markers,
    schedule,
    summarize,
)

SCENES = [
    Phase(0, "static", 50001),
    Phase(6, "animation", 50002),
    Phase(12, "hidden", None),
    Phase(16, "restored", 50003),
]


def measurements():
    rows = [dict(kind="render", at_s=p.at, slot=i) for i, p in enumerate(SCENES)]
    rows += [
        dict(kind="gap", at_s=12.5, slot=2),
        dict(kind="restart", at_s=16.3, slot=3),
        dict(kind="resource", at_s=0, rss_mib=120),
        dict(kind="resource", at_s=17, rss_mib=125),
    ]
    for index, p in enumerate(SCENES):
        if p.marker is not None:
            rows.append(
                dict(
                    kind="sample",
                    at_s=p.at + 0.4,
                    done_s=p.at + 0.6,
                    session=1 + int(index == 3),
                    seq=1 if index != 1 else 4,
                    generation=1,
                    markers=[p.marker],
                    wait_ms=44,
                    age_ms=12 if index else None,
                )
            )
    return rows


def test_schedule_keeps_one_three_hour_budget_and_repeated_real_hidden_gaps():
    plan = schedule(10800, 1)
    assert plan[0].at == 0 and plan[-1].at < 10800
    assert all(a.at < b.at for a, b in zip(plan, plan[1:], strict=False))
    assert {p.mode for p in plan} == {"animation", "static", "hidden", "restored"}
    assert sum(p.mode == "hidden" for p in plan) >= 2
    assert all(plan[i + 1].mode == "restored" for i, p in enumerate(plan) if p.mode == "hidden")
    markers = [p.marker for p in plan if p.marker]
    assert len(markers) == len(set(markers)) and max(markers) < 60000


@pytest.mark.parametrize("seconds,interval", [(0, 1), (20, 0), (20, 3), (float("nan"), 1)])
def test_unusable_budgets_rejected_before_opening_gui(seconds, interval):
    with pytest.raises(ValueError):
        schedule(seconds, interval)


def test_score_separates_frame_coalescing_from_missing_events():
    result = summarize(SCENES, measurements(), 20, 20.01)
    assert result["observed_scope_passed"] and not result["three_hours_observed"]
    assert not result["acceptance_18_complete"] and "system_energy" in result["not_exercised"]
    assert result["coalesced_frames"] == 2 and not result["missing_events"]
    assert result["fallback_samples"] == 1 and result["stream_age_p95_ms"] == 12
    assert result["event_p95_ms"] == 600 and result["collector_rss_delta_mib"] == 5
    assert result["gap_seconds"] == 4 and result["harness_restarts"] == 1


@pytest.mark.parametrize("kind", ["gap", "restart", "sample", "render"])
def test_missing_evidence_cannot_pass(kind):
    rows = [row for row in measurements() if row["kind"] != kind]
    assert not summarize(SCENES, rows, 20, 20.05)["observed_scope_passed"]


def test_not_rendered_stale_and_missing_ocr_are_distinct():
    rows = measurements()
    rows[-1]["markers"] = [50001]
    rows[-2]["markers"] = []
    rows = [row for row in rows if row.get("slot") != 1]
    result = summarize(SCENES, rows, 20, 20)
    assert result["missing_events"] == [50002, 50003] and result["not_rendered"] == [1]
    assert result["wrong_marker_samples"] == result["empty_marker_samples"] == 1
    assert not result["observed_scope_passed"]


def test_duplicate_seq_unplanned_errors_and_short_duration_are_explicit():
    rows = measurements()
    rows[-2]["seq"] = 1
    assert summarize(SCENES, rows, 20, 20)["seq_violations"] == 1
    assert not summarize(SCENES, measurements(), 10800, 30)["observed_scope_passed"]
    assert not summarize(SCENES, measurements(), 20, 20, error="PermissionError")["observed_scope_passed"]


def test_only_fixture_identity_and_numeric_markers_are_retained():
    window = SimpleNamespace(pid=11, window_id=22, title="soak")
    check_owner(window, 11, 22, "soak")
    for target in (
        None,
        SimpleNamespace(pid=19, window_id=22, title="soak"),
        SimpleNamespace(pid=11, window_id=22, title="other"),
    ):
        with pytest.raises(RuntimeError):
            check_owner(target, 11, 22, "soak")
    assert extract_markers([SimpleNamespace(label="EVENT 50001 / 550012 / private")]) == [50001]


def test_samples_taken_while_hidden_fail_scope():
    rows = measurements()
    rows.append(
        dict(
            kind="sample",
            at_s=14,
            done_s=14.3,
            session=1,
            seq=5,
            generation=1,
            markers=[50002],
            wait_ms=10,
            age_ms=5,
        )
    )
    result = summarize(SCENES, rows, 20, 20)
    assert result["hidden_samples"] == 1 and not result["observed_scope_passed"]


def test_late_and_incomplete_sampling_exposes_coverage_holes():
    rows = measurements()
    result = summarize(SCENES, rows, 20, 20, interval=1)
    assert result["missed_visible_polls"] > 0
    assert result["visible_stall_max_s"] >= 5


@pytest.mark.parametrize("fault", [None, "permission", "other", "visible"])
def test_real_session_lifetime_with_synthetic_native_stream(monkeypatch, fault):
    from PIL import Image

    from reflexdive.mac import stream
    from reflexdive.types import CapturedFrame, Rect, WindowInfo
    from scripts import verify_task_soak as soak

    state = SimpleNamespace(now=0.0, index=-1, opens=0, closes=0)
    window = WindowInfo(22, 11, "Demo", "test.fixture", soak.TITLE, Rect(0, 0, 200, 100))

    def delay(seconds):
        state.now += seconds

    def pending(*args):
        return state.index + 1 < len(SCENES) and SCENES[state.index + 1].at <= state.now

    def receive():
        state.index += 1
        return state.index, SCENES[state.index].at

    class Camera:
        def __init__(self, target, **kwargs):
            assert target == window

        def start(self):
            state.opens += 1

        def close(self):
            state.closes += 1

        def read(self, after_seq, **kwargs):
            if state.index == 2:
                raise soak.CaptureError(
                    "Unexpected pixel format" if fault == "other" else "Window not observable"
                )
            if fault == "visible":
                raise soak.CaptureError("Window not observable")
            frame = CapturedFrame(Image.new("RGB", (2, 2)), window.bounds, window, captured_at=state.now)
            return stream.StreamFrame(frame, after_seq + 1, 1, False, state.now)

    monkeypatch.setattr(stream, "WindowStream", Camera)
    monkeypatch.setattr(
        soak, "time", SimpleNamespace(sleep=delay, monotonic=lambda: state.now, time=lambda: state.now)
    )
    monkeypatch.setattr(soak, "find_window", lambda query: window)
    monkeypatch.setattr(soak, "rss_mib", lambda: 100)
    monkeypatch.setattr(soak, "screen_recording_granted", lambda: fault != "permission")
    monkeypatch.setattr(
        soak,
        "extract_ocr_candidates",
        lambda *a, **kw: [SimpleNamespace(label=str(SCENES[state.index].marker))],
    )
    rows = []

    def run():
        soak.collect(
            SimpleNamespace(poll=pending, recv=receive),
            11,
            22,
            SCENES,
            0,
            20,
            1,
            lambda kind, at, **kw: rows.append(dict(kind=kind, at_s=at, **kw)),
        )

    if fault is None:
        run()
        assert state.opens == state.closes == 2
        assert summarize(SCENES, rows, 20, 20)["observed_scope_passed"]
    else:
        with pytest.raises(soak.CaptureError):
            run()
        assert state.opens == state.closes == 1


@pytest.mark.parametrize("fault", ["permission", "existing", "budget"])
def test_cli_preflight_preserves_existing_files_without_opening_window(tmp_path, monkeypatch, fault):
    import sys
    from unittest.mock import Mock

    from scripts import verify_task_soak as soak

    output = tmp_path / "soak.json"
    if fault == "existing":
        output.write_text("keep")
    args = ["verify_task_soak", "--seconds", "-1" if fault == "budget" else "20", "--output", str(output)]
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr(soak, "screen_recording_granted", lambda: fault != "permission")
    context = Mock(side_effect=AssertionError("no fixture allowed"))
    monkeypatch.setattr(soak.multiprocessing, "get_context", context)
    with pytest.raises(SystemExit) as exc:
        soak.main()
    assert exc.value.code == 2
    assert output.read_text() == "keep" if output.exists() else fault != "existing"
    context.assert_not_called()


@pytest.mark.parametrize("fault", ["timeout", "interrupted", "permission"])
def test_cli_persists_partial_telemetry_and_closes_child_even_when_interrupted(tmp_path, monkeypatch, fault):
    import json
    import sys
    from unittest.mock import Mock

    from scripts import verify_task_soak as soak

    output = tmp_path / "soak.json"
    monkeypatch.setattr(sys, "argv", ["verify_task_soak", "--seconds", "20", "--output", str(output)])
    monkeypatch.setattr(soak, "screen_recording_granted", lambda: True)
    ctx, pipe, child, proc = Mock(), Mock(), Mock(), Mock()
    ctx.Pipe.return_value = pipe, child
    ctx.Process.return_value = proc
    proc.is_alive.return_value = fault == "timeout"
    pipe.poll.return_value = fault != "timeout"
    pipe.recv.return_value = 22
    monkeypatch.setattr(soak.multiprocessing, "get_context", lambda method: ctx)

    def fail(*args):
        write = args[-1]
        write("resource", 0, rss_mib=110)
        if fault == "permission":
            raise PermissionError("sensitive diagnostic")
        raise KeyboardInterrupt()

    monkeypatch.setattr(soak, "collect", fail)
    assert soak.main() == 1
    report = json.loads(output.read_text())
    assert not report["observed_scope_passed"] and not report["three_hours_observed"]
    assert (
        report["error"]
        == {"timeout": "TimeoutError", "interrupted": "KeyboardInterrupt", "permission": "PermissionError"}[
            fault
        ]
    )
    assert "sensitive" not in output.read_text()
    assert output.with_suffix(".events.jsonl").exists()
    proc.terminate.assert_called_once()
    pipe.close.assert_called_once()


def test_child_fixture_hides_and_restores_only_its_own_window_without_activation():
    from unittest.mock import Mock

    from scripts.verify_task_soak import render_scene

    window, title, status = Mock(), Mock(), Mock()
    for scene in SCENES:
        render_scene(window, [title, status], scene)
    window.orderOut_.assert_called_once_with(None)
    window.orderBack_.assert_called_once_with(None)
    window.makeKeyAndOrderFront_.assert_not_called()
    window.orderFrontRegardless.assert_not_called()
    assert [c.args[0] for c in title.setStringValue_.call_args_list] == [
        "EVENT 50001",
        "EVENT 50002",
        "EVENT 50003",
    ]
