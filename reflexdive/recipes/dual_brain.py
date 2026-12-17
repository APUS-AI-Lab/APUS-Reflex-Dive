"""Dual-Brain Task Executor (`rdive do`) — uniting Reflex-First + Freefall/Open-Skydive Dual-Brain.

1. Reflex-First Fast Path (<1 s): If the goal is a direct click/toggle/open action
   and Reflex selects a candidate with high confidence, executes silently via AXPress
   WITHOUT ever waking a slow planner.
2. Dual-Brain Escalation: If the goal needs multi-step orchestration or free-text
   input (e.g. "Search for Reflex and open result 2"), calls the configured Slow-Brain
   Planner, gates EVERY step through Reflex Safety Brake, and verifies completion
   after every step via Reflex `goal_verifier` (saving redundant slow-brain turns!).
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Callable

from ..client.planner import PlannerError, SlowBrainPlanner
from ..client.reflex import ReflexClient
from ..config import Config
from ..engine.loop import execute_safe_click, resolve_target_window, sense
from ..engine.safety import evaluate_safety
from ..mac.ax import set_candidate_text
from ..mac.overlay import notify_macos, show_point_overlay
from ..types import SafetyVerdict

NEEDS_TYPING_RE = re.compile(
    r"\b(type|enter|search|write|fill|input|query)\b|(输入|搜索|填写|打字|查找)",
    re.IGNORECASE,
)


@dataclass
class DoResult:
    completed: bool
    used_slow_planner: bool
    steps_executed: list[str] = field(default_factory=list)
    stopped_by_safety: bool = False
    safety: SafetyVerdict | None = None
    total_ms: float = 0.0
    notes: str = ""


def run_do(
    client: ReflexClient,
    cfg: Config,
    *,
    goal: str,
    window_query: str | None = None,
    max_turns: int = 4,
    show_halo: bool = True,
    dry_run: bool = False,
    allow_mouse: bool | None = None,
    force_planner: bool = False,
    log: Callable[[str], None] = print,
) -> DoResult:
    t0 = time.perf_counter()
    window = resolve_target_window(window_query)
    label = window.display_label if window else "Primary Display"
    log(f"[do] Goal on {label!r}: {goal!r}")

    steps_executed: list[str] = []
    needs_typing = bool(NEEDS_TYPING_RE.search(goal))

    # ------------------------------------------------------------------
    # Fast Path: Reflex-First single-pass direct execution (0 slow turns)
    # ------------------------------------------------------------------
    if not force_planner and not needs_typing:
        snap = sense(window, max_edge=cfg.max_edge, use_ocr=cfg.use_ocr, collect_candidates=True)
        cand, conf, risk_prob, done_prob, resp = client.decide_target(
            frame=snap.frame, goal=goal, candidates=snap.candidates
        )
        log(
            f"[do/fast] target={cand.label if cand else None!r} (conf={conf:.2f}, "
            f"risk={risk_prob:.2f}, done={done_prob:.2f}) [{resp.latency_ms:.0f}ms]"
        )
        if done_prob >= 0.85:
            return DoResult(
                completed=True,
                used_slow_planner=False,
                total_ms=(time.perf_counter() - t0) * 1000.0,
                notes="Reflex fast-path verified goal already complete.",
            )
        if cand is not None and conf >= 0.65:
            acted, method, verdict = execute_safe_click(
                cand,
                risk_prob=risk_prob,
                action_text=goal,
                cfg=cfg,
                dry_run=dry_run,
                allow_mouse=allow_mouse,
            )
            if not verdict.allowed:
                if show_halo:
                    show_point_overlay(
                        cand.global_rect,
                        label=f"BRAKE ({verdict.level}): {cand.label}",
                        seconds=3.5,
                        color="red" if verdict.level == "red" else "amber",
                    )
                notify_macos("APUS Reflex Safety Brake", verdict.reason, subtitle=label)
                return DoResult(
                    completed=False,
                    used_slow_planner=False,
                    stopped_by_safety=True,
                    safety=verdict,
                    total_ms=(time.perf_counter() - t0) * 1000.0,
                    notes=verdict.reason,
                )
            if acted:
                steps_executed.append(f"fast-click {cand.label or cand.cid} ({method})")
                if show_halo:
                    show_point_overlay(
                        cand.global_rect,
                        label=f"Done: {cand.label or cand.cid}",
                        seconds=2.0,
                        color="green",
                    )
                return DoResult(
                    completed=True,
                    used_slow_planner=False,
                    steps_executed=steps_executed,
                    safety=verdict,
                    total_ms=(time.perf_counter() - t0) * 1000.0,
                    notes="Completed via Reflex-First fast path (zero slow-brain calls).",
                )

    # ------------------------------------------------------------------
    # Dual-Brain Path: Slow Planner + Reflex Safety Gate + Goal Verifier
    # ------------------------------------------------------------------
    planner = SlowBrainPlanner(cfg)
    for turn in range(1, max_turns + 1):
        snap = sense(window, max_edge=cfg.max_edge, use_ocr=cfg.use_ocr, collect_candidates=True)
        by_id = {c.cid: c for c in snap.candidates}

        try:
            plan_steps, p_ms, provider = planner.plan(
                goal=goal, frame=snap.frame, candidates=snap.candidates, history=steps_executed
            )
        except PlannerError as exc:
            return DoResult(
                completed=False,
                used_slow_planner=True,
                steps_executed=steps_executed,
                total_ms=(time.perf_counter() - t0) * 1000.0,
                notes=str(exc),
            )
        log(f"[do/turn {turn}] Planner ({provider}, {p_ms:.0f}ms) proposed {len(plan_steps)} step(s)")

        if not plan_steps:
            break

        for step in plan_steps:
            if step.action == "done":
                return DoResult(
                    completed=True,
                    used_slow_planner=True,
                    steps_executed=steps_executed,
                    total_ms=(time.perf_counter() - t0) * 1000.0,
                    notes=step.reason or "Planner marked task complete.",
                )
            if step.action == "wait":
                time.sleep(0.8)
                continue

            cand = by_id.get(step.cid)
            if cand is None:
                log(f"[do] Skipping unknown candidate {step.cid!r}")
                continue

            # Reflex Risk Gate BEFORE executing each planned step
            risk_resp = client.ask(
                state={
                    "goal": goal,
                    "planned_action": step.action,
                    "target": cand.prompt_line(),
                    "text_to_type": step.text if step.action == "type" else "",
                },
                questions={
                    "risk": {
                        "type": "noul",
                        "instructions": (
                            "Is executing this UI action risky or irreversible "
                            "(payment, outbound send, deletion, security/password input)?"
                        ),
                    }
                },
            )
            risk_prob = risk_resp.prob("risk")
            verdict = evaluate_safety(
                risk_prob=risk_prob,
                candidate=cand,
                action_text=f"{step.action} {cand.label} {step.text}",
                risk_threshold=cfg.risk_threshold,
                block_threshold=cfg.block_threshold,
            )
            if not verdict.allowed:
                log(f"[do] SAFETY BRAKE ({verdict.level}) on {cand.label!r}: {verdict.reason}")
                if show_halo:
                    show_point_overlay(
                        cand.global_rect,
                        label=f"BRAKE: {cand.label}",
                        seconds=3.5,
                        color="red",
                    )
                return DoResult(
                    completed=False,
                    used_slow_planner=True,
                    steps_executed=steps_executed,
                    stopped_by_safety=True,
                    safety=verdict,
                    total_ms=(time.perf_counter() - t0) * 1000.0,
                    notes=verdict.reason,
                )

            if step.action == "click":
                ok, method, _ = execute_safe_click(
                    cand,
                    risk_prob=risk_prob,
                    action_text=goal,
                    cfg=cfg,
                    dry_run=dry_run,
                    allow_mouse=allow_mouse,
                )
                steps_executed.append(f"click {cand.label or cand.cid} -> {ok} ({method})")
            elif step.action == "type":
                if dry_run:
                    ok, method = True, f"dry_run type {step.text!r}"
                else:
                    ok, method = set_candidate_text(cand, step.text, submit=step.submit)
                steps_executed.append(f"type {step.text!r} into {cand.label or cand.cid} -> {ok} ({method})")
            time.sleep(0.35)

        # Reflex Goal Verifier AFTER planned steps (Open Skydive / Freefall style — avoids extra slow turn!)
        post_snap = sense(window, max_edge=cfg.max_edge, use_ocr=False, collect_candidates=False)
        _, _, _, done_prob, v_resp = client.decide_target(
            frame=post_snap.frame, goal=goal, candidates=[]
        )
        log(f"[do/verify] Reflex goal_verifier step_done={done_prob:.3f} [{v_resp.latency_ms:.0f}ms]")
        if done_prob >= 0.80:
            return DoResult(
                completed=True,
                used_slow_planner=True,
                steps_executed=steps_executed,
                total_ms=(time.perf_counter() - t0) * 1000.0,
                notes=f"Verified complete by Reflex goal_verifier (p={done_prob:.2f}) without extra slow turn.",
            )

    return DoResult(
        completed=False,
        used_slow_planner=True,
        steps_executed=steps_executed,
        total_ms=(time.perf_counter() - t0) * 1000.0,
        notes="Reached max turns before Reflex verified completion.",
    )
