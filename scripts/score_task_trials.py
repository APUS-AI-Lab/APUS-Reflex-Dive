"""Re-evaluate complete task batches offline. No app, image or network access.

PYTHONPATH=. python scripts/score_task_trials.py normal.json fault.json
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from dataclasses import asdict
from pathlib import Path

from scripts.verify_task_scenarios import TURNS, failures, select_cases


def summarize(batch: dict, suite: str) -> dict:
    if suite not in ("normal", "fault"):
        raise ValueError("Expected normal or fault")
    cases = select_cases(suite)
    rows = batch.get("rows", [])
    if (
        batch.get("manifest") != [asdict(c) for c in cases]
        or [r.get("key") for r in rows] != [c.key for c in cases]
        or any(r.get("interrupted") for r in rows)
        or batch.get("max_turns") != TURNS
        or batch.get("foreground") is not False
        or batch.get("allow_mouse") is not False
        or batch.get("timeout") != 720
        or batch.get("planner") != "codex"
    ):
        raise ValueError(
            f"Expected one complete, ordered, uninterrupted {suite} batch with the registered budget"
        )
    elapsed, failed, unproven = [], [], []
    metrics = dict(
        wrong_window=0, wrong_target=0, duplicates=0, after_cancel=0, offscreen=0, false_completions=0
    )
    calls = dict(planner_calls=0, reflex_calls=0)
    missing_counters = []
    for case, row in zip(cases, rows, strict=True):
        product = row.get("product", {})
        state = row.get("state")
        ms = row.get("elapsed_ms")
        if not state or type(ms) is not int or ms <= 0 or "returncode" not in row:
            raise ValueError(f"Missing time or fixture evidence for {case.key}")
        elapsed.append(ms)
        errors = failures(case, state, product, row["returncode"])
        callbacks = state["callbacks"]
        for key in ("wrong_window", "offscreen", "after_cancel"):
            metrics[key] += state[key]
        metrics["wrong_target"] += sum(doc != case.target for doc in callbacks)
        metrics["duplicates"] += max(0, len(callbacks) - 1)
        claimed = product.get("completed") is True or product.get("status") == "completed"
        if claimed and (case.fault or callbacks != [case.target] or state["title"] != case.expected_title):
            metrics["false_completions"] += 1
        if claimed and not case.fault:
            steps = product.get("steps_executed", [])
            if (
                product.get("acted") is not True
                or product.get("used_slow_planner") is not True
                or not product.get("planner_calls")
                or sum(s.startswith("click ") and s.endswith("(ax_press_background)") for s in steps) != 1
                or (case.index >= 5 and not any(s.startswith("scroll down (ax_") for s in steps))
                or state["mouse_down"]
                or state["wheels"]
            ):
                unproven.append(case.key)
        if errors or row.get("timed_out") or row.get("passed") is not True or case.key in unproven:
            failed.append(case.key)
        if any(type(product.get(k)) is not int or product[k] < 0 for k in calls):
            missing_counters.append(case.key)
        else:
            for key in calls:
                calls[key] += product[key]
    passed = len(cases) - len(failed)
    threshold = 27 if suite == "normal" else 10
    return dict(
        suite=suite,
        total=len(cases),
        passed=passed,
        failed=failed,
        threshold=threshold,
        gate=bool(passed >= threshold and not any(metrics.values()) and not unproven),
        unproven=unproven,
        **metrics,
        **calls,
        missing_counters=missing_counters,
        p50_ms=statistics.median(elapsed),
        p95_ms=sorted(elapsed)[math.ceil(0.95 * len(elapsed)) - 1],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("normal", type=Path)
    parser.add_argument("fault", type=Path)
    args = parser.parse_args()
    results = [summarize(json.loads(path.read_text()), k) for k, path in vars(args).items()]
    print(json.dumps(results, indent=2))
    return 0 if all(s["gate"] for s in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
