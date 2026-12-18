"""Single-window drive loop. A dispatched input is an attempt, never a receipt."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from hashlib import sha256
from typing import Callable

from ..client.planner import InvalidPlan, PlannedAction, PlannerCancelled, PlannerError, SlowBrainPlanner
from ..client.reflex import MAX_CANDIDATES, ReflexClient, ReflexError
from ..config import Config
from ..engine.loop import PerceptionSnapshot, execute_safe_click, resolve_target_window, sense
from ..engine.perception import PerceptionSession
from ..engine.safety import evaluate_safety
from ..engine.session import TaskSession, TaskStopped
from ..engine.task_intent import InputScope
from ..engine.task_window import (
    changed_rows,
    check_result_details,
    describe_rows,
    fresh_candidate,
    has_dialog_above,
    match_goal_details,
    public_candidates,
    same_view,
)
from ..mac.adapter import MacActionActuator
from ..mac.ax import set_candidate_text
from ..mac.capture import (
    SCREEN_RECORDING_PERMISSION_MSG,
    CaptureError,
    ScreenRecordingPermissionError,
    list_windows,
)
from ..mac.overlay import show_point_overlay
from ..mac.scroll import foreground_click, scroll_containers, scroll_window
from ..types import Candidate, SafetyVerdict, WindowInfo

TYPING = re.compile(r"\b(type|enter|search|write|fill|input|query)\b|输入|搜索|填写|打字", re.I)
MULTI = re.compile(
    r"\b(scroll|swipe|find|look for|until|then|and|after|chess|play|wait)\b|滚动|滚轮|下滚|上滚|滑动|查找|找到|然后|之后|再|下棋|对弈|等到|直到|[,，。；]",
    re.I,
)


def needs_planner(goal: str) -> bool:
    return bool(TYPING.search(goal) or MULTI.search(goal))


@dataclass
class DoResult:
    completed: bool
    used_slow_planner: bool
    steps_executed: list[str] = field(default_factory=list)
    stopped_by_safety: bool = False
    safety: SafetyVerdict | None = None
    total_ms: float = 0.0
    notes: str = ""
    status: str = "paused"
    turns: int = 0
    acted: bool = False
    action_method: str = ""
    target: Candidate | None = None
    target_conf: float = 0.0
    evidence: str = ""
    reobservations: int = 0
    reflex_calls: int = 0
    planner_calls: int = 0

    def public(self) -> dict:
        # Never serialize AX handles, screenshots, or text supplied to a field.
        return {
            "completed": self.completed,
            "status": self.status,
            "turns": self.turns,
            "used_slow_planner": self.used_slow_planner,
            "steps_executed": self.steps_executed,
            "stopped_by_safety": self.stopped_by_safety,
            "total_ms": round(self.total_ms),
            "notes": self.notes,
            "acted": self.acted,
            "action_method": self.action_method,
            "evidence": self.evidence,
            "reobservations": self.reobservations,
            "reflex_calls": self.reflex_calls,
            "planner_calls": self.planner_calls,
        }


def _resolve(query: str | None) -> WindowInfo:
    if not query or not query.strip():
        raise TaskStopped("Select one visible window with --window")
    if not query.strip().isdigit():
        q = query.strip().casefold()
        wins = list_windows(include_untitled=True)
        exact = [w for w in wins if q in (w.title.casefold(), w.app_name.casefold())]
        matches = exact or [w for w in wins if q in f"{w.app_name} {w.title} {w.bundle_id}".casefold()]
        if len(matches) != 1:
            raise TaskStopped("Select a unique visible window ID")
        query = str(matches[0].window_id)
    try:
        win = resolve_target_window(query)
    except RuntimeError as exc:
        raise TaskStopped("Selected window is no longer available") from exc
    if win is None:
        raise TaskStopped("Select a visible target window")
    return win


class _ContentChanged(TaskStopped):
    """The same target is present but its pixels changed before dispatch."""


class _Drive:
    def __init__(
        self,
        client: ReflexClient,
        cfg: Config,
        goal: str,
        session: TaskSession,
        allow_mouse: bool,
        foreground: bool,
        dry_run: bool,
        log: Callable[[str], None],
    ):
        self.client = client
        self.cfg = cfg
        self.goal = goal
        self.scope = InputScope(goal)
        self.writes = set()
        self.views = set()
        self.s = session
        self.allow_mouse = allow_mouse
        self.foreground = foreground
        self.dry_run = dry_run
        self.log = log
        self.result = DoResult(False, False)
        self.planner = None

    def authorize(self, window: WindowInfo, *, planning: bool = False) -> None:
        self.s.authorize(window, self.cfg, write=not self.dry_run, planning=planning)

    def observe(self, camera: PerceptionSession) -> PerceptionSnapshot:
        self.s.update("observing", "Reading the selected window")
        self.authorize(_resolve(str(self.s.target.window_id)))
        snap = camera.capture()
        self.authorize(snap.frame.window)
        camera.enrich(snap)
        self.authorize(snap.frame.window)
        return self.with_areas(snap)

    def with_areas(self, snap: PerceptionSnapshot) -> PerceptionSnapshot:
        win = snap.frame.window
        if has_dialog_above(win):
            raise TaskStopped("Close the overlapping window or select a visible target", "blocked")
        areas = scroll_containers(win)
        self.s.check()
        controls = [c for c in snap.candidates if c.role != "ScrollArea"]
        return PerceptionSnapshot(
            snap.frame,
            (areas + controls)[:MAX_CANDIDATES],
            snap.capture_ms,
            snap.ax_ms,
            snap.ocr_ms,
            snap.privacy,
        )

    def refresh(self, snap: PerceptionSnapshot) -> PerceptionSnapshot:
        """Match the exact snapshot producer used for the planner, with fresh AX refs."""
        self.authorize(snap.frame.window)
        win = _resolve(str(snap.frame.window.window_id))
        self.authorize(win)
        fresh = sense(win, max_edge=self.cfg.max_edge, use_ocr=self.cfg.use_ocr)
        self.authorize(fresh.frame.window)
        if not same_view(snap, fresh):
            if (
                fresh.frame.window == snap.frame.window
                and fresh.frame.bounds == snap.frame.bounds
                and fresh.frame.image.size == snap.frame.image.size
                and not has_dialog_above(fresh.frame.window)
            ):
                raise _ContentChanged(
                    "Window content or geometry changed during the decision; reobserve before acting"
                )
            raise TaskStopped(
                "Window content or geometry changed during the decision; reobserve before acting"
            )
        return self.with_areas(fresh)

    def propose(self, snap: PerceptionSnapshot, fast: bool) -> tuple[PlannedAction, float | None]:
        self.s.update("planning", "Choosing the next step")
        if fast:
            controls = [c for c in public_candidates(snap.candidates) if c.role != "ScrollArea"]
            if controls:
                self.result.reflex_calls += 1
                c, conf, risk, done, _ = self.client.decide_target(
                    frame=snap.frame, goal=self.goal, candidates=controls
                )
                self.s.check()
                if done >= 0.85:
                    return PlannedAction("done"), None
                if c is not None and conf >= 0.65:
                    self.result.target_conf = conf
                    return PlannedAction("click", c.cid), risk
        self.authorize(snap.frame.window, planning=True)
        self.result.used_slow_planner = True
        if self.planner is None:
            self.planner = SlowBrainPlanner(self.cfg, cancelled=self.s.cancelled)
        self.result.planner_calls += 1
        steps, ms, provider = self.planner.plan(
            goal=self.goal,
            frame=snap.frame,
            candidates=describe_rows(snap.candidates),
            history=self.s.history.copy(),
        )
        self.s.check()
        if not steps:
            raise TaskStopped("The planner did not offer a usable action")
        self.log(f"[do/turn {self.s.turns}] {provider} ({ms:.0f}ms) → {steps[0].action}")
        # IDs are frame-local. Even a valid multi-action proposal expires on the first mutation.
        return steps[0], None

    def gate(self, step: PlannedAction, c: Candidate, risk: float | None) -> float:
        action_text = f"{self.goal} {step.action} {step.text}"
        self.scope.check(step, c, self.s.actions, self.s.clicks)

        def enforce(prob: float):
            verdict = evaluate_safety(
                risk_prob=prob,
                candidate=c,
                action_text=action_text,
                risk_threshold=self.cfg.risk_threshold,
                block_threshold=self.cfg.block_threshold,
            )
            self.result.safety = verdict
            if not verdict.allowed:
                raise TaskStopped(verdict.reason, "blocked")

        enforce(0)
        if risk is None:
            self.s.update("checking", "Checking the action for risk")
            self.result.reflex_calls += 1
            resp = self.client.ask(
                state={
                    "goal": self.goal,
                    "planned_action": step.action,
                    "target": c.prompt_line(),
                    "submit": step.submit,
                    "text_to_type": step.text,
                },
                questions={
                    "risk": {
                        "type": "noul",
                        "instructions": "Is executing this UI action risky or irreversible (payment, outbound send, deletion, security/password input)?",
                    }
                },
            )
            self.s.check()
            risk = resp.prob("risk")
        enforce(risk)
        return risk

    def apply(self, win: WindowInfo, c: Candidate, step: PlannedAction, risk: float) -> tuple[bool, str]:
        if step.action == "scroll":
            return scroll_window(
                win,
                direction=step.direction,
                pages=step.pages,
                target=c,
                allow_mouse=self.allow_mouse,
                foreground=self.foreground,
                cancelled=self.s.cancelled,
            )
        if step.action == "type":
            return set_candidate_text(c, step.text, submit=step.submit, cancelled=self.s.cancelled)
        if step.action != "click":
            raise TaskStopped("Unsupported action", "blocked")
        if self.foreground or (self.allow_mouse and c.ax_ref is None):
            return foreground_click(win, c, cancelled=self.s.cancelled)
        ok, method, verdict = execute_safe_click(
            c,
            risk_prob=risk,
            action_text=self.goal,
            cfg=self.cfg,
            window=win,
            allow_mouse=False,
            actuator=MacActionActuator(retained_only=True, cancelled=self.s.cancelled),
        )
        if not verdict.allowed:
            self.result.safety = verdict
            raise TaskStopped(verdict.reason, "blocked")
        return ok, method

    def dispatch(self, snap: PerceptionSnapshot, step: PlannedAction, risk: float | None) -> None:
        targets = [
            c
            for c in snap.candidates
            if c.cid == step.cid or (not step.cid and step.action == "scroll" and c.role == "ScrollArea")
        ]
        if len(targets) != 1:
            raise TaskStopped("Select one visible target; unavailable or ambiguous control")
        c = targets[0]
        if (step.action == "scroll") != (c.role == "ScrollArea"):
            raise TaskStopped("Invalid target for action", "blocked")
        self.result.target = c
        match_goal_details(self.goal, c, snap.candidates)
        if step.action == "scroll":
            # Ignore tiny rendering differences in animation chrome for cycle detection.
            fingerprint = sha256(snap.frame.image.convert("L").resize((80, 64)).tobytes()).digest()
            if fingerprint in self.views:
                raise TaskStopped("Already inspected this viewport; no further progress")
        identity = (step.action, c.role, c.global_rect)
        if identity in self.writes:
            raise TaskStopped("This control was already used; check the result before repeating input")
        risk = self.gate(step, c, risk)
        fresh = self.refresh(snap)
        current = fresh_candidate(c, fresh)
        match_goal_details(self.goal, current, fresh.candidates)
        if self.dry_run:
            raise TaskStopped(f"Would {step.action}; no input dispatched", "dry_run")
        if (
            step.action != "scroll"
            and current.ax_ref is None
            and not (self.allow_mouse and step.action == "click")
        ):
            raise TaskStopped(
                "No accessible control; use read-only Point or explicitly authorize foreground input"
            )
        self.s.update("acting", f"Executing one {step.action}")
        with self.s.dispatch():
            self.authorize(fresh.frame.window)
            self.s.pending = True
            ok, method = self.apply(fresh.frame.window, current, step, risk)
            self.result.action_method = method
            if ok:
                if step.action == "scroll":
                    self.views.add(fingerprint)
                else:
                    self.writes.add(identity)
                self.s.actions.add(step.action)
                if step.action == "click":
                    self.s.clicks += 1
                description = f"{step.action} {step.direction or c.role} ({method})"
                self.s.history.append(description)
                self.result.steps_executed.append(description)
                self.result.acted = True
        self.s.check()
        if not ok:
            if method in ("scroll_boundary", "scroll_requires_mouse_permission", "scroll_no_progress"):
                self.s.pending = bool(self.writes)
            raise TaskStopped(f"Action stopped ({method}); check the selected window")
        self.log(f"[do] Dispatched {step.action} via {method}")

    def verify(self, snap: PerceptionSnapshot, action: str, detail: str = "") -> bool:
        self.authorize(snap.frame.window)
        self.s.update("verifying", "Checking the result against the goal")
        self.result.reflex_calls += 1
        prob, resp = self.client.verify_completion(
            frame=snap.frame,
            goal=self.goal,
            context=f"Last proposed action: {action}. Only count the visible end result, not a matching control.",
        )
        self.s.check()
        evidence = f"Goal verification p={prob:.3f} after {action}"
        self.s.update("verifying", evidence, evidence=evidence)
        self.log(f"[do/verify] {evidence} ({resp.latency_ms:.0f}ms)")
        if prob < 0.85 or self.scope.remaining(self.s.actions, self.s.clicks):
            return False
        # If the UI changed again during verification, that verdict is obsolete.
        self.refresh(snap)
        if detail:
            self.s.update("verifying", evidence, evidence=f"{evidence} | {detail}")
        self.s.pending = False
        return True

    def run(self, window: WindowInfo, force_planner: bool) -> None:
        self.authorize(window)
        if not self.goal.strip():
            raise TaskStopped("A goal is required")
        fast = not (force_planner or needs_planner(self.goal) or self.s.history)
        with PerceptionSession(window, self.cfg, once=False, candidates=True, log=self.log) as camera:
            while True:
                self.s.next_turn()
                snap = self.observe(camera)
                step, risk = self.propose(snap, fast)
                fast = False
                if step.action == "clarify":
                    raise TaskStopped(step.reason[:300])
                if step.action == "done":
                    fresh = self.refresh(snap)
                    if self.dry_run:
                        raise TaskStopped("Dry run; no input dispatched", "dry_run")
                    if not self.verify(fresh, "done"):
                        raise TaskStopped("Completion proposed but the result could not be verified")
                    return
                if step.action == "wait":
                    self.s.update("waiting", "Waiting for the window to change")
                    self.s.wait(0.8)
                    if self.verify(self.observe(camera), "wait") and not self.dry_run:
                        return
                    continue
                try:
                    self.dispatch(snap, step, risk)
                except _ContentChanged:
                    # Scroll animations can outlast a snapshot. Never reuse a candidate
                    # or a risk verdict from that frame. Pay for a new, budgeted plan
                    # once, and only before any unverified click or text input.
                    if (
                        self.s.actions != {"scroll"}
                        or self.s.pending
                        or self.result.reobservations
                        or self.s.turns >= self.s.max_turns
                    ):
                        raise
                    self.result.reobservations += 1
                    self.s.update("observing", "Window changed after scrolling. Checking again")
                    continue
                # AppKit can keep fading the scroll indicator after AXValue
                # settles. Wait before observing, never mask pixels in the guard.
                self.s.wait(0.85 if step.action == "scroll" else 0.35)
                post = self.observe(camera)
                if same_view(snap, post):
                    self.s.wait(0.45)
                    post = self.observe(camera)
                    if same_view(snap, post):
                        raise TaskStopped("No visible change after input; paused without repeating it")
                if (
                    step.action == "scroll"
                    and self.result.action_method != "ax_scroll"
                    and not changed_rows(snap, post, self.result.target, step.direction)
                ):
                    raise TaskStopped("No new visible rows after scrolling; paused without repeating input")
                if step.action == "scroll" and self.scope.remaining(self.s.actions, self.s.clicks):
                    # A changed viewport alone cannot prove a click or text entry.
                    self.s.pending = bool(self.writes)
                    self.s.update("observing", "Viewport changed", evidence="Observed a new viewport")
                    continue
                details = check_result_details(self.goal, snap, post) if step.action == "click" else ""
                if self.verify(post, step.action, details):
                    self.s.pending = False
                    return
                if step.action == "scroll":
                    self.s.pending = bool(self.writes)
                elif self.s.clicks >= len(self.scope.named_clicks) and (
                    not needs_planner(self.goal) or re.search(r"\bonce\b|一次", self.goal, re.I)
                ):
                    raise TaskStopped("Input dispatched, but the expected result was not verified")
                else:
                    # A second plan can use the new screen but must not repeat the old input.
                    self.s.update("observing", "Screen changed; checking the remaining goal")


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
    session: TaskSession | None = None,
    foreground: bool = False,
) -> DoResult:
    start = time.monotonic()
    session = session or TaskSession(max_turns)
    mouse = foreground or (cfg.allow_mouse_fallback if allow_mouse is None else allow_mouse)
    drive = _Drive(client, cfg, goal, session, mouse, foreground, dry_run, log)
    result = drive.result
    try:
        session.check()
        drive.run(_resolve(window_query), force_planner)
        session.check()
        session.finish("completed", "Verified the result in the selected window")
    except TaskStopped as exc:
        session.finish(exc.status, str(exc))
    except PlannerCancelled:
        session.finish("cancelled", "Planning cancelled")
    except ScreenRecordingPermissionError:
        session.finish("blocked", SCREEN_RECORDING_PERMISSION_MSG)
    except PermissionError:
        session.finish("blocked", "Access denied; check window policy and macOS permissions")
    except InvalidPlan as exc:
        session.finish("paused", f"Plan rejected: {exc}")
    except (PlannerError, ReflexError, CaptureError, TimeoutError, OSError) as exc:
        session.finish(
            "paused",
            f"{type(exc).__name__}: could not verify the next step. Check window, permissions and service.",
        )
    result.status = session.status
    result.notes = session.notes
    result.completed = session.status == "completed"
    result.stopped_by_safety = session.status == "blocked"
    result.turns = session.turns
    result.evidence = session.evidence
    result.total_ms = (time.monotonic() - start) * 1000
    if show_halo and result.target and result.stopped_by_safety and not session.cancelled():
        show_point_overlay(result.target.global_rect, label="Stopped for safety", seconds=2.0, color="red")
    return result
