"""Per-recipe window session. Never retain actionable AX objects across decisions."""

from __future__ import annotations

import time
from typing import Callable

from ..config import Config
from ..core.privacy import evaluate_app_policy
from ..mac.adapter import MacActionActuator
from ..mac.ax import collect_window_candidates
from ..mac.capture import CaptureError
from ..mac.ocr import merge_candidates
from ..types import Candidate, CapturedFrame, SafetyVerdict, WindowInfo
from .incremental import IncrementalOCR
from .loop import PerceptionSnapshot, default_source, execute_safe_click, sense


class PerceptionSession:
    """Scope the stream and OCR cache to a single invocation, including exceptional exits."""

    def __init__(
        self,
        window: WindowInfo | None,
        cfg: Config,
        *,
        once: bool,
        candidates: bool,
        log: Callable[[str], None],
        ordered: bool = False,
    ):
        self.window = window
        self.cfg = cfg
        self.log = log
        self.ordered = ordered
        self.candidates = candidates
        self.streaming = bool(window and not once and cfg.stream_capture)
        self.ocr = (
            IncrementalOCR()
            if window and not once and candidates and cfg.use_ocr and cfg.incremental_ocr
            else None
        )
        self.active = self.streaming or self.ocr is not None
        self.stream = None
        self.seq = 0
        self.generation = None
        self.discontinuous = False
        self._fallback = False
        self._since_refresh = 0

    def _check(self, window: WindowInfo | None) -> None:
        if (
            window is None
            or self.window is None
            or not window.on_screen
            or (window.pid, window.window_id, window.bundle_id)
            != (self.window.pid, self.window.window_id, self.window.bundle_id)
        ):
            raise CaptureError("Target window changed")
        policy = evaluate_app_policy(
            window, self.cfg.privacy_policies, include_defaults=self.cfg.include_default_privacy_guards
        )
        local = self.cfg.backend == "mlx" and self.cfg.mlx_mode == "inprocess"
        if not policy.capture_allowed or (not policy.remote_allowed and not local):
            raise PermissionError(policy.reason)

    def __enter__(self) -> PerceptionSession:
        if self.window is not None:
            self._check(self.window)
        if self.streaming:
            from ..mac.stream import WindowStream

            self.stream = WindowStream(self.window, max_edge=self.cfg.max_edge)
            try:
                self.stream.start()
            except BaseException:
                self.stream.close()
                raise
        return self

    def __exit__(self, *exc: object) -> None:
        if self.ocr is not None:
            self.ocr.reset()
        if self.stream is not None:
            self.stream.close()

    def capture(self) -> PerceptionSnapshot:
        if not self.active:
            if self.window is not None:
                self._check(self.window)
            snap = sense(
                self.window,
                max_edge=self.cfg.max_edge,
                use_ocr=self.cfg.use_ocr and self.candidates,
                collect_candidates=self.candidates,
            )
            if self.window is not None:
                self._check(snap.frame.window)
            return snap
        self._check(self.window)
        if self.stream is None:
            snap = sense(self.window, max_edge=self.cfg.max_edge, collect_candidates=False)
        else:
            start = time.perf_counter()
            packet = self.stream.read(after_seq=self.seq, ordered=self.ordered)
            snap = PerceptionSnapshot(packet.frame, [], (time.perf_counter() - start) * 1000, 0, 0)
            self.discontinuous = self.generation is not None and packet.generation != self.generation
            if packet.gap or self.discontinuous:
                if self.ocr is not None:
                    self.ocr.reset()
                self.log("[vision] Frame gap or window change; invalidated cached regions")
            self.seq, self.generation = packet.seq, packet.generation
            if packet.fallback != self._fallback:
                self.log("[vision] Single-window refresh" if packet.fallback else "[vision] Stream resumed")
                self._fallback = packet.fallback
        self._check(snap.frame.window)
        return snap

    def enrich(self, snap: PerceptionSnapshot, *, force: bool = False) -> None:
        """Call only after the recipe has decided to process this frame."""
        if not self.active or not self.candidates:
            return
        if self.streaming and not self._fallback:
            # Stream frames are change signals. For actions use the same snapshot
            # producer for both the model input and the pre-press identity check.
            canonical = sense(snap.frame.window, max_edge=self.cfg.max_edge, collect_candidates=False)
            self._check(canonical.frame.window)
            if canonical.frame.window != snap.frame.window:
                raise CaptureError("Window changed while preparing action")
            snap.frame = canonical.frame
            snap.capture_ms += canonical.capture_ms
        if self.ocr is None:
            snap.candidates, snap.ax_ms, snap.ocr_ms = default_source().collect_candidates(
                snap.frame, use_ocr=self.cfg.use_ocr
            )
            return
        start = time.perf_counter()
        ax = collect_window_candidates(snap.frame.window)
        snap.ax_ms = (time.perf_counter() - start) * 1000
        start = time.perf_counter()
        # Also refresh on continuously changing windows where Watch never skips.
        force = force or self._since_refresh >= 4
        text = self.ocr.extract(snap.frame, force=force)
        self._since_refresh = 0 if force else self._since_refresh + 1
        snap.ocr_ms = (time.perf_counter() - start) * 1000
        snap.candidates = merge_candidates(ax, text)

    def _revalidate(self, frame: CapturedFrame, target: Candidate) -> Candidate | None:
        self._check(frame.window)
        fresh = sense(frame.window, max_edge=self.cfg.max_edge, use_ocr=self.cfg.use_ocr)
        self._check(fresh.frame.window)
        if (
            not fresh.frame.window.on_screen
            or fresh.frame.window != frame.window
            or fresh.frame.bounds != frame.bounds
            or fresh.frame.image.size != frame.image.size
        ):
            self.log("[vision] Window geometry, title or visibility changed")
            return None
        matches = [
            c
            for c in fresh.candidates
            if c.role == target.role
            and c.label == target.label
            and c.global_rect == target.global_rect
            and c.source == target.source
        ]
        if len(matches) != 1 or matches[0].ax_ref is None or matches[0].is_secure:
            self.log("[vision] Target identity, availability or security changed")
            return None
        if fresh.frame.image != frame.image:
            from PIL import ImageChops

            diff = ImageChops.difference(fresh.frame.image, frame.image)
            delta = diff.getbbox()
            self.log(f"[vision] Frame changed during decision, differing area={delta}")
            return None
        return matches[0]

    def click(
        self,
        frame: CapturedFrame,
        target: Candidate,
        *,
        risk_prob: float,
        action_text: str,
        dry_run: bool,
        allow_mouse: bool | None,
        sweeper_mode: bool = False,
    ) -> tuple[bool, str, SafetyVerdict]:
        if self.window is None:
            reason = "Select a single window before requesting actions"
            return False, reason, SafetyVerdict("red", False, 1.0, reason, True)
        else:
            current = self._revalidate(frame, target)
            if current is None:
                reason = "Target changed or missing unique accessible control; action cancelled"
                return False, reason, SafetyVerdict("red", False, 1.0, reason, True)
            target = current
            actuator = MacActionActuator(retained_only=True)
        return execute_safe_click(
            target,
            risk_prob=risk_prob,
            action_text=action_text,
            cfg=self.cfg,
            dry_run=dry_run,
            allow_mouse=allow_mouse,
            sweeper_mode=sweeper_mode,
            actuator=actuator,
            window=frame.window,
        )
