"""Real-time state event bus & fail-closed Emergency Brake shared across UI & Hardware.

Subscribers can include:
- macOS Menu Bar / SwiftUI HUD (Software Pro edition)
- Reflex Puck / Reflex Dock physical LED ring, OLED display, & haptic motor (Hardware edition)
- Local telemetry / audit logs
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable


class ReflexState(str, Enum):
    """Canonical copilot operational state mapped to HUD badges & hardware LED colors."""

    IDLE = "idle"
    WATCHING = "watching"
    LISTENING = "listening"
    THINKING = "thinking"
    GREEN_ACT = "green_act"
    YELLOW_CONFIRM = "yellow_confirm"
    RED_BLOCK = "red_block"
    E_STOP = "e_stop"
    PRIVACY_LOCKED = "privacy_locked"
    QUICK_CLIP = "quick_clip"


class CompanionInput(str, Enum):
    """Physical or global hotkey companion events routed back into the Reflex engine."""

    E_STOP = "e_stop"
    E_STOP_RELEASE = "e_stop_release"
    CONFIRM = "confirm"
    REJECT = "reject"
    KNOB_CW = "knob_cw"
    KNOB_CCW = "knob_ccw"
    PTT_DOWN = "ptt_down"
    PTT_UP = "ptt_up"
    MIC_HW_MUTE = "mic_hw_mute"
    MIC_HW_UNMUTE = "mic_hw_unmute"
    PRIVACY_KILL_ON = "privacy_kill_on"
    PRIVACY_KILL_OFF = "privacy_kill_off"
    QUICK_CLIP = "quick_clip"
    LOOK_POINT = "look_point"


@dataclass(frozen=True)
class StateEvent:
    state: ReflexState
    recipe: str = ""
    summary: str = ""
    risk_prob: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)


@dataclass(frozen=True)
class CompanionInputEvent:
    kind: CompanionInput
    source: str = "software"
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)


class EmergencyBrake:
    """Thread-safe fail-closed latch that immediately halts all actuation on E-Stop or Kill Switch."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._engaged = False
        self._generation = 0
        self._reason = ""
        self._engaged_at = 0.0

    @property
    def generation(self) -> int:
        """Increasing stop count, so releasing the latch cannot revive old plans."""
        with self._lock:
            return self._generation

    @property
    def is_engaged(self) -> bool:
        with self._lock:
            return self._engaged

    @property
    def reason(self) -> str:
        with self._lock:
            return self._reason

    def engage(self, reason: str = "Emergency stop engaged") -> None:
        with self._lock:
            self._generation += 1
            self._engaged = True
            self._reason = reason
            self._engaged_at = time.time()

    def release(self) -> None:
        with self._lock:
            self._engaged = False
            self._reason = ""
            self._engaged_at = 0.0


class StateEventBus:
    """Lightweight pub/sub bus synchronizing engine states with Pro UI and Hardware companions."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state_subs: list[Callable[[StateEvent], None]] = []
        self._input_subs: list[Callable[[CompanionInputEvent], None]] = []
        self._last_state: StateEvent = StateEvent(state=ReflexState.IDLE)
        self.brake = EmergencyBrake()

    @property
    def last_state(self) -> StateEvent:
        with self._lock:
            return self._last_state

    def subscribe_state(self, callback: Callable[[StateEvent], None]) -> Callable[[], None]:
        with self._lock:
            self._state_subs.append(callback)

        def _unsubscribe() -> None:
            with self._lock:
                if callback in self._state_subs:
                    self._state_subs.remove(callback)

        return _unsubscribe

    def subscribe_input(self, callback: Callable[[CompanionInputEvent], None]) -> Callable[[], None]:
        with self._lock:
            self._input_subs.append(callback)

        def _unsubscribe() -> None:
            with self._lock:
                if callback in self._input_subs:
                    self._input_subs.remove(callback)

        return _unsubscribe

    def emit_state(
        self,
        state: ReflexState,
        *,
        recipe: str = "",
        summary: str = "",
        risk_prob: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> StateEvent:
        ev = StateEvent(
            state=state,
            recipe=recipe,
            summary=summary,
            risk_prob=risk_prob,
            metadata=dict(metadata or {}),
        )
        with self._lock:
            self._last_state = ev
            subs = list(self._state_subs)
        for cb in subs:
            try:
                cb(ev)
            except Exception:
                # Telemetry/companion listener errors must never break safety execution.
                pass
        return ev

    def emit_input(
        self,
        kind: CompanionInput,
        *,
        source: str = "software",
        payload: dict[str, Any] | None = None,
    ) -> CompanionInputEvent:
        ev = CompanionInputEvent(kind=kind, source=source, payload=dict(payload or {}))
        if kind in (CompanionInput.E_STOP, CompanionInput.PRIVACY_KILL_ON):
            reason = (
                "Physical privacy kill-switch active"
                if kind == CompanionInput.PRIVACY_KILL_ON
                else f"Emergency stop from {source}"
            )
            self.brake.engage(reason)
            self.emit_state(
                ReflexState.PRIVACY_LOCKED if kind == CompanionInput.PRIVACY_KILL_ON else ReflexState.E_STOP,
                summary=reason,
            )
        elif kind in (CompanionInput.E_STOP_RELEASE, CompanionInput.PRIVACY_KILL_OFF):
            self.brake.release()
            self.emit_state(ReflexState.IDLE, summary=f"Brake released by {source}")

        with self._lock:
            subs = list(self._input_subs)
        for cb in subs:
            try:
                cb(ev)
            except Exception:
                pass
        return ev
