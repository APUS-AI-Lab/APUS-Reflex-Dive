"""Recipe 1: Universal background screen Watchdog (`rdive watch`).

Silently watches ANY background macOS window without stealing focus.
Static frames are skipped locally in <2 ms; visual changes trigger a single
APUS-Reflex pass to check the user's condition and optionally click a safe button.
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
from ..mac.overlay import notify_macos, show_point_overlay, speak_macos
from ..types import Candidate, CapturedFrame, SafetyVerdict


@dataclass
class WatchResult:
    triggered: bool
    trigger_prob: float
    checks: int
    skipped_static: int
    reflex_ms: float
    action_taken: bool = False
    action_method: str = ""
    target: Candidate | None = None
    safety: SafetyVerdict | None = None


def run_watch(
    client: ReflexClient,
    cfg: Config,
    *,
    condition: str,
    window_query: str | None = None,
    then_action: str = "",
    interval: float = 1.5,
    threshold: float = 0.70,
    min_diff: float = 0.008,
    once: bool = False,
    max_checks: int = 0,
    notify: bool = True,
    speak: bool = False,
    show_halo: bool = True,
    dry_run: bool = False,
    allow_mouse: bool | None = None,
    log: Callable[[str], None] = print,
) -> WatchResult:
    window = resolve_target_window(window_query)
    label = window.display_label if window else "Primary Display"
    log(f"[watch] Watching {label!r} until: {condition!r}")
    if then_action:
        log(f"[watch] Safe follow-up action on trigger: {then_action!r}")

    prev_frame: CapturedFrame | None = None
    checks = 0
    skipped_static = 0
    consecutive_skips = 0
    last_prob = 0.0
    last_ms = 0.0

    with PerceptionSession(
        window, cfg, once=once, candidates=bool(then_action), log=log, ordered=False
    ) as session:
        while True:
            snap = session.capture()
            signal_frame = snap.frame
            if session.discontinuous:
                prev_frame = None
            diff = frame_diff_score(
                prev_frame.image if prev_frame else None, snap.frame.image, color=session.active
            )
            if prev_frame is not None and diff < min_diff and consecutive_skips < 4 and not once:
                skipped_static += 1
                consecutive_skips += 1
                time.sleep(interval)
                continue
            session.enrich(snap, force=consecutive_skips == 4)
            consecutive_skips = 0

            checks += 1
            triggered, prob, target, conf, risk_prob, resp = client.decide_watch(
                frame=snap.frame,
                condition=condition,
                prev_frame=prev_frame,
                auto_action=then_action,
                candidates=snap.candidates if then_action else None,
            )
            last_prob = prob
            last_ms = resp.latency_ms
            is_hit = prob >= threshold
            log(
                f"[watch #{checks}] triggered={is_hit} (p={prob:.3f}, diff={diff:.3f}, "
                f"reflex={resp.latency_ms:.0f}ms)"
            )

            if is_hit:
                action_taken = False
                action_method = ""
                verdict: SafetyVerdict | None = None

                if then_action and target is not None and conf >= 0.50:
                    action_taken, action_method, verdict = session.click(
                        snap.frame,
                        target,
                        risk_prob=risk_prob,
                        action_text=then_action,
                        dry_run=dry_run,
                        allow_mouse=allow_mouse,
                    )
                    log(
                        f"[watch] Follow-up target={target.label!r} ({target.cid}, conf={conf:.2f}) "
                        f"-> safety={verdict.level} taken={action_taken} ({action_method})"
                    )
                    if show_halo:
                        color = "green" if action_taken else ("amber" if verdict.level == "yellow" else "red")
                        show_point_overlay(
                            target.global_rect,
                            label=f"Watch: {target.label or target.cid}",
                            seconds=3.5,
                            color=color,
                        )

                if notify:
                    msg = f"Matched: {condition}"
                    if action_taken and target is not None:
                        msg += f" -> Clicked {target.label or target.cid}"
                    elif verdict is not None and not verdict.allowed:
                        msg += f" -> Safety brake ({verdict.level}): needs your confirmation"
                    notify_macos("APUS Reflex Watchdog", msg, subtitle=label)
                if speak:
                    speak_macos(f"Watchdog triggered: {condition}")

                return WatchResult(
                    triggered=True,
                    trigger_prob=prob,
                    checks=checks,
                    skipped_static=skipped_static,
                    reflex_ms=resp.latency_ms,
                    action_taken=action_taken,
                    action_method=action_method,
                    target=target,
                    safety=verdict,
                )

            prev_frame = signal_frame
            if once or (max_checks > 0 and checks >= max_checks):
                return WatchResult(
                    triggered=False,
                    trigger_prob=last_prob,
                    checks=checks,
                    skipped_static=skipped_static,
                    reflex_ms=last_ms,
                )
            time.sleep(interval)
