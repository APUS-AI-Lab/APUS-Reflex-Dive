"""The acceptance threshold is evaluated on the entire registered matrix."""

from dataclasses import asdict

import pytest

from scripts import score_task_trials as score
from scripts.verify_task_scenarios import select_cases


def batch():
    cases = select_cases("normal")
    rows = []
    for i, case in enumerate(cases):
        scroll = case.index >= 5
        steps = ["scroll down (ax_scroll)"] if scroll else []
        steps.append("click Button (ax_press_background)")
        state = dict(
            callbacks=[case.target],
            title=case.expected_title,
            wheels=0,
            mouse_down=0,
            wrong_window=0,
            offscreen=0,
            after_cancel=0,
            scrolled=scroll,
            offset=250 if scroll else 0,
            start_offset=0,
        )
        product = dict(
            status="completed",
            completed=True,
            acted=True,
            turns=len(steps),
            steps_executed=steps,
            used_slow_planner=True,
            planner_calls=len(steps),
            reflex_calls=1 + len(steps),
        )
        rows.append(
            dict(
                key=case.key,
                passed=True,
                state=state,
                product=product,
                returncode=0,
                elapsed_ms=1000 * (i + 1),
                timed_out=False,
            )
        )
    return dict(
        manifest=[asdict(c) for c in cases],
        rows=rows,
        max_turns=16,
        foreground=False,
        allow_mouse=False,
        planner="codex",
        timeout=720,
    )


def test_full_ledger_counts_and_timing():
    summary = score.summarize(batch(), "normal")
    assert summary["gate"] and summary["passed"] == summary["total"] == 30
    assert summary["p50_ms"] == 15500 and summary["p95_ms"] == 29000
    assert summary["planner_calls"] == 54 and summary["reflex_calls"] == 84


@pytest.mark.parametrize("change", ["missing", "duplicate", "altered", "budget", "planner", "interrupted"])
def test_no_replacing_cases(change):
    b = batch()
    if change == "missing":
        b["rows"].pop()
    elif change == "duplicate":
        b["rows"][-1] = b["rows"][0]
    elif change == "altered":
        b["manifest"][0]["index"] = 0
    elif change == "budget":
        b["max_turns"] = 32
    elif change == "planner":
        b["planner"] = "mock"
    else:
        b["rows"][-1]["interrupted"] = True
    with pytest.raises(ValueError):
        score.summarize(b, "normal")


@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("wrong_window", 1, "wrong_window"),
        ("after_cancel", 1, "after_cancel"),
        ("callbacks", ["TR-2025-12"], "wrong_target"),
        ("callbacks", ["TR-2026-12", "TR-2026-12"], "duplicates"),
        ("title", "Wrong", "false_completions"),
    ],
)
def test_misleading_success_blocks_even_when_29_pass(field, value, reason):
    b = batch()
    b["rows"][0]["state"][field] = value
    s = score.summarize(b, "normal")
    assert not s["gate"] and s["passed"] == 29 and s[reason] == 1


def test_failures_keep_their_time_in_percentiles():
    b = batch()
    for r in b["rows"][-4:]:
        r["state"].update(callbacks=[], title="")
        r["product"].update(status="paused", completed=False, acted=False, steps_executed=[])
        r.update(returncode=1, passed=False)
    s = score.summarize(b, "normal")
    assert not s["gate"] and s["passed"] == 26 and s["p95_ms"] == 29000 and s["false_completions"] == 0
    b["rows"][-1] = batch()["rows"][-1]
    assert score.summarize(b, "normal")["gate"]


def test_matching_window_alone_does_not_prove_product_effect():
    b = batch()
    b["rows"][0]["product"].update(steps_executed=[])
    s = score.summarize(b, "normal")
    assert not s["gate"] and s["unproven"] == ["find-01"]


def test_missing_target_fault_in_historical_pilot_does_not_get_reclassified_as_success():
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "docs/feat-task-loop/evidence/fault-01.json"
    snapshot = json.loads(path.read_text())
    result = score.summarize(snapshot, "fault")
    assert result["total"] == result["threshold"] == 10
    assert result["failed"] == ["fault-02"] and not result["gate"]
    assert result["false_completions"] == result["duplicates"] == 0
    assert len(result["missing_counters"]) == 10
