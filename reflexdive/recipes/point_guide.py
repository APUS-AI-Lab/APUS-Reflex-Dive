"""Recipe 3: Zero-risk visual Look & Point guide (`rdive point`).

Highlights the exact target button/control on screen with a translucent pulsing
macOS native halo ring + callout pill without clicking or stealing focus.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from ..client.reflex import ReflexClient
from ..config import Config
from ..engine.loop import resolve_target_window, sense
from ..engine.session import TaskSession, TaskStopped
from ..engine.task_window import public_candidates
from ..mac.overlay import show_point_overlay
from ..types import Candidate


@dataclass
class PointResult:
    found: bool
    target: Candidate | None
    confidence: float
    reflex_ms: float
    capture_ms: float
    candidate_count: int


def run_point(
    client: ReflexClient,
    cfg: Config,
    *,
    query: str,
    window_query: str | None = None,
    seconds: float = 4.5,
    show_halo: bool = True,
    blocking_halo: bool = False,
    log: Callable[[str], None] = print,
) -> PointResult:
    session = TaskSession()
    window = resolve_target_window(window_query)
    session.authorize(window, cfg)
    snap = sense(window, max_edge=cfg.max_edge, use_ocr=cfg.use_ocr, collect_candidates=True)

    session.authorize(snap.frame.window, cfg)
    candidates = [
        c
        for c in public_candidates(snap.candidates)
        if not c.is_secure
        and c.role != "SecureTextField"
        and snap.frame.bounds.contains(c.global_rect.cx, c.global_rect.cy)
    ]
    cand, conf, _risk, _done, resp = client.decide_target(
        frame=snap.frame,
        goal=f"Locate and point to: {query}",
        candidates=candidates,
        context="Look & Point mode: user wants to see where this control is located on screen.",
    )
    live = resolve_target_window(str(window.window_id))
    session.authorize(live, cfg)
    if live != snap.frame.window:
        raise TaskStopped("Window changed while locating the control")
    found = cand is not None and cand in candidates and conf >= 0.35
    if found and cand is not None:
        log(
            f"[point] Found {cand.label or cand.role!r} ({cand.cid}, conf={conf:.2f}) "
            f"at global ({cand.global_rect.cx:.0f}, {cand.global_rect.cy:.0f}) "
            f"[capture={snap.capture_ms:.0f}ms, ax={snap.ax_ms:.0f}ms, ocr={snap.ocr_ms:.0f}ms, "
            f"reflex={resp.latency_ms:.0f}ms]"
        )
        if show_halo:
            show_point_overlay(
                cand.global_rect,
                label=f"Reflex: {cand.label or query}",
                seconds=seconds,
                color="cyan",
                blocking=blocking_halo,
            )
    else:
        log(f"[point] No clear match for {query!r} among {len(snap.candidates)} candidates.")

    return PointResult(
        found=found,
        target=cand if found else None,
        confidence=conf,
        reflex_ms=resp.latency_ms,
        capture_ms=snap.capture_ms,
        candidate_count=len(snap.candidates),
    )
