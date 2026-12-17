"""Recipe 4: Pop-up & Ad Sweeper (`rdive sweep`).

Watches a window and automatically dismisses non-essential annoyances (cookie banners,
"Skip Ad" buttons, promo/login nags, update prompts) in sub-second latency while
strictly refusing to touch payment, deletion, install, or permission controls.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from ..client.reflex import ReflexClient
from ..config import Config
from ..engine.loop import resolve_target_window
from ..engine.perception import PerceptionSession
from ..mac.capture import frame_diff_score
from ..mac.overlay import show_point_overlay
from ..types import Candidate, CapturedFrame, SafetyVerdict


@dataclass
class SweepResult:
    detected: bool
    annoyance_prob: float
    dismissed: bool
    dismiss_method: str
    target: Candidate | None
    confidence: float
    reflex_ms: float
    safety: SafetyVerdict | None
    sweeps_total: int


def run_sweep(
    client: ReflexClient,
    cfg: Config,
    *,
    window_query: str | None = None,
    interval: float = 1.5,
    annoyance_threshold: float = 0.65,
    min_diff: float = 0.008,
    once: bool = False,
    max_checks: int = 0,
    show_halo: bool = True,
    dry_run: bool = False,
    allow_mouse: bool | None = None,
    log: Callable[[str], None] = print,
) -> SweepResult:
    window = resolve_target_window(window_query)
    label = window.display_label if window else "Primary Display"
    log(f"[sweep] Guarding {label!r} against pop-ups & ad overlays (Ctrl+C to stop)...")

    prev_frame: CapturedFrame | None = None
    checks = 0
    sweeps_total = 0
    last_result = SweepResult(
        detected=False,
        annoyance_prob=0.0,
        dismissed=False,
        dismiss_method="none",
        target=None,
        confidence=0.0,
        reflex_ms=0.0,
        safety=None,
        sweeps_total=0,
    )

    with PerceptionSession(window, cfg, once=once, candidates=True, log=log, ordered=False) as session:
        while True:
            snap = session.capture()
            signal_frame = snap.frame
            if session.discontinuous:
                prev_frame = None
            diff = frame_diff_score(
                prev_frame.image if prev_frame else None, snap.frame.image, color=session.active
            )
            if prev_frame is not None and diff < min_diff and not once:
                time.sleep(interval)
                continue

            session.enrich(snap)
            checks += 1
            annoy_prob, cand, conf, risk_prob, resp = client.decide_sweep(
                frame=snap.frame, candidates=snap.candidates
            )
            detected = annoy_prob >= annoyance_threshold and cand is not None and conf >= 0.45

            dismissed = False
            method = "no_annoyance"
            verdict: SafetyVerdict | None = None

            if detected and cand is not None:
                dismissed, method, verdict = session.click(
                    snap.frame,
                    cand,
                    risk_prob=risk_prob,
                    action_text=f"dismiss annoyance popup via {cand.label}",
                    dry_run=dry_run,
                    sweeper_mode=True,
                    allow_mouse=allow_mouse,
                )
                if dismissed:
                    sweeps_total += 1
                log(
                    f"[sweep #{checks}] annoyance={annoy_prob:.3f} target={cand.label!r} "
                    f"({cand.cid}, conf={conf:.2f}, risk={risk_prob:.2f}) -> "
                    f"safety={verdict.level} dismissed={dismissed} ({method}) [{resp.latency_ms:.0f}ms]"
                )
                if show_halo:
                    color = "green" if dismissed else "red"
                    show_point_overlay(
                        cand.global_rect,
                        label=f"Swept: {cand.label or 'Popup'}"
                        if dismissed
                        else f"Skipped ({verdict.level})",
                        seconds=1.8,
                        color=color,
                    )
            else:
                log(
                    f"[sweep #{checks}] clean (annoyance={annoy_prob:.3f}, "
                    f"target={cand.cid if cand else 'NONE'}, reflex={resp.latency_ms:.0f}ms)"
                )

            last_result = SweepResult(
                detected=detected,
                annoyance_prob=annoy_prob,
                dismissed=dismissed,
                dismiss_method=method,
                target=cand,
                confidence=conf,
                reflex_ms=resp.latency_ms,
                safety=verdict,
                sweeps_total=sweeps_total,
            )
            prev_frame = signal_frame
            if once or (max_checks > 0 and checks >= max_checks):
                return last_result
            time.sleep(interval)
