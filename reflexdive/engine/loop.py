"""Shared Sense -> Reflex -> Safety -> Act building blocks.

Supports dependency injection of `ScreenSource`, `ActionActuator`, and `StateEventBus`
so the exact same recipes run transparently across:
- macOS Software Edition (`MacScreenSource` + `MacActionActuator`)
- Reflex Dock Hardware Edition (`HardwareCaptureSource` + `HardwareHIDActuator`)
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Mapping

from ..client.mlx_local import MLXReflexClient
from ..client.reflex import ReflexClient
from ..config import Config
from ..core.events import ReflexState, StateEventBus
from ..core.interfaces import ActionActuator, ScreenSource
from ..core.privacy import PrivacyDecision, PrivacyPolicy, evaluate_app_policy
from ..mac.adapter import MacActionActuator, MacScreenSource
from ..mac.capture import frontmost_app_name
from ..types import Candidate, CapturedFrame, SafetyVerdict, WindowInfo
from .safety import evaluate_safety

_DEFAULT_BUS = StateEventBus()
_DEFAULT_SOURCE = MacScreenSource()
_DEFAULT_ACTUATOR = MacActionActuator(brake=_DEFAULT_BUS.brake)


def default_event_bus() -> StateEventBus:
    return _DEFAULT_BUS


def default_source() -> ScreenSource:
    return _DEFAULT_SOURCE


def default_actuator() -> ActionActuator:
    return _DEFAULT_ACTUATOR


@dataclass
class PerceptionSnapshot:
    frame: CapturedFrame
    candidates: list[Candidate]
    capture_ms: float
    ax_ms: float
    ocr_ms: float
    privacy: PrivacyDecision | None = None


def resolve_target_window(
    window_query: str | None,
    *,
    source: ScreenSource | None = None,
) -> WindowInfo | None:
    if not window_query:
        return None
    src = source or _DEFAULT_SOURCE
    win = src.find_window(window_query)
    if win is None:
        raise RuntimeError(
            f"No visible window matched {window_query!r} on {src.source_id}. "
            "Run `rdive windows` to list open windows."
        )
    return win


def sense(
    window: WindowInfo | None,
    *,
    max_edge: int = 1280,
    use_ocr: bool = True,
    collect_candidates: bool = True,
    source: ScreenSource | None = None,
    privacy_rules: Mapping[str, PrivacyPolicy | str] | None = None,
    enforce_privacy: bool = False,
    event_bus: StateEventBus | None = None,
) -> PerceptionSnapshot:
    """Capture the target window (or full display) and build a <=220 candidate table."""
    src = source or _DEFAULT_SOURCE
    bus = event_bus or _DEFAULT_BUS

    privacy = evaluate_app_policy(window, privacy_rules) if enforce_privacy else None
    if privacy is not None and not privacy.capture_allowed:
        bus.emit_state(ReflexState.PRIVACY_LOCKED, summary=privacy.reason)
        raise PermissionError(privacy.reason)

    t0 = time.perf_counter()
    frame = (
        src.capture_window(window, max_edge=max_edge)
        if window is not None
        else src.capture_display(max_edge=max_edge)
    )
    capture_ms = (time.perf_counter() - t0) * 1000.0

    if not collect_candidates:
        return PerceptionSnapshot(
            frame=frame,
            candidates=[],
            capture_ms=capture_ms,
            ax_ms=0.0,
            ocr_ms=0.0,
            privacy=privacy,
        )

    merged, ax_ms, ocr_ms = src.collect_candidates(frame, use_ocr=use_ocr)
    return PerceptionSnapshot(
        frame=frame,
        candidates=merged,
        capture_ms=capture_ms,
        ax_ms=ax_ms,
        ocr_ms=ocr_ms,
        privacy=privacy,
    )


def execute_safe_click(
    candidate: Candidate,
    *,
    risk_prob: float,
    action_text: str,
    cfg: Config,
    dry_run: bool = False,
    sweeper_mode: bool = False,
    allow_mouse: bool | None = None,
    actuator: ActionActuator | None = None,
    event_bus: StateEventBus | None = None,
    window: WindowInfo | None = None,
    privacy_rules: Mapping[str, PrivacyPolicy | str] | None = None,
) -> tuple[bool, str, SafetyVerdict]:
    """Run fail-closed brake, privacy gate, & hybrid safety gate before silent background click."""
    bus = event_bus or _DEFAULT_BUS
    act = actuator or _DEFAULT_ACTUATOR

    # 1. Physical / software emergency stop interlock (fail-closed)
    if bus.brake.is_engaged or act.is_locked():
        reason = bus.brake.reason or "Actuator locked by emergency stop or privacy kill-switch"
        verdict = SafetyVerdict(
            level="red",
            allowed=False,
            risk_prob=1.0,
            reason=f"Emergency Brake: {reason}",
            hard_guard_triggered=True,
        )
        bus.emit_state(ReflexState.E_STOP, summary=verdict.reason, risk_prob=1.0)
        return False, verdict.reason, verdict

    # 2. App-level privacy & anti-detection policy gate (e.g., WeChat READ_ONLY)
    if window is not None:
        rules = privacy_rules if privacy_rules is not None else cfg.privacy_policies
        pdec = evaluate_app_policy(
            window, rules, include_defaults=cfg.include_default_privacy_guards
        )
        if not pdec.act_allowed:
            verdict = SafetyVerdict(
                level="red",
                allowed=False,
                risk_prob=max(0.95, float(risk_prob or 0.0)),
                reason=pdec.reason,
                hard_guard_triggered=True,
            )
            bus.emit_state(ReflexState.PRIVACY_LOCKED, summary=verdict.reason, risk_prob=verdict.risk_prob)
            return False, verdict.reason, verdict

    # 3. Hybrid deterministic + Reflex three-zone safety gate
    verdict = evaluate_safety(
        risk_prob=risk_prob,
        candidate=candidate,
        action_text=action_text,
        risk_threshold=cfg.risk_threshold,
        block_threshold=cfg.block_threshold,
        sweeper_mode=sweeper_mode,
    )
    if not verdict.allowed:
        bus.emit_state(
            ReflexState.RED_BLOCK if verdict.level == "red" else ReflexState.YELLOW_CONFIRM,
            summary=verdict.reason,
            risk_prob=verdict.risk_prob,
            metadata={"candidate": candidate.label, "cid": candidate.cid},
        )
        return False, verdict.reason, verdict

    if dry_run:
        bus.emit_state(
            ReflexState.GREEN_ACT,
            summary=f"dry_run: {candidate.label or candidate.cid}",
            risk_prob=verdict.risk_prob,
        )
        return True, f"dry_run: would click {candidate.label!r} ({candidate.cid})", verdict

    use_mouse = cfg.allow_mouse_fallback if allow_mouse is None else allow_mouse
    ok, method = act.click(candidate, allow_mouse_fallback=use_mouse)
    bus.emit_state(
        ReflexState.GREEN_ACT if ok else ReflexState.IDLE,
        summary=f"{candidate.label or candidate.cid} ({method})",
        risk_prob=verdict.risk_prob,
    )
    return ok, method, verdict


def make_client(cfg: Config) -> ReflexClient:
    """Instantiate Remote APUS-Reflex, Local Apple Silicon MLX, or Local Ollama backend."""
    remote = ReflexClient(
        cfg.reflex_url,
        model=cfg.reflex_model,
        protocol=getattr(cfg, "remote_protocol", "auto"),
        api_key=cfg.api_key,
        timeout=cfg.timeout,
        max_edge=cfg.max_edge,
        jpeg_quality=cfg.jpeg_quality,
        draw_som_tags=cfg.draw_som_tags,
    )
    if cfg.backend == "remote":
        return remote

    local_mlx = MLXReflexClient(
        mlx_url=cfg.mlx_url,
        model=cfg.mlx_model,
        mode=cfg.mlx_mode,
        max_tokens=cfg.mlx_max_tokens,
        timeout=max(cfg.timeout, 35.0),
        max_edge=min(cfg.max_edge, 1024),
        jpeg_quality=cfg.jpeg_quality,
        draw_som_tags=cfg.draw_som_tags,
    )
    if cfg.backend == "mlx":
        return local_mlx

    ollama_base = (getattr(cfg, "ollama_url", "http://127.0.0.1:11434") or "http://127.0.0.1:11434").rstrip("/")
    ollama_v1 = ollama_base if ollama_base.endswith("/v1") else f"{ollama_base}/v1"
    local_ollama = MLXReflexClient(
        mlx_url=ollama_v1,
        model=getattr(cfg, "ollama_model", "qwen2.5vl:7b") or "qwen2.5vl:7b",
        mode="openai_http",
        max_tokens=cfg.mlx_max_tokens,
        timeout=max(cfg.timeout, 40.0),
        max_edge=min(cfg.max_edge, 1024),
        jpeg_quality=cfg.jpeg_quality,
        draw_som_tags=cfg.draw_som_tags,
    )
    if cfg.backend == "ollama":
        return local_ollama

    # backend == "auto": Remote APUS-Reflex -> Local Apple Silicon MLX -> Local Ollama
    if remote.health()[0]:
        return remote
    if local_mlx.health()[0]:
        return local_mlx
    if local_ollama.health()[0]:
        return local_ollama
    return remote


__all__ = [
    "PerceptionSnapshot",
    "default_actuator",
    "default_event_bus",
    "default_source",
    "execute_safe_click",
    "frontmost_app_name",
    "make_client",
    "resolve_target_window",
    "sense",
]
