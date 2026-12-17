"""Shared core contracts enabling multi-edition & hardware-agnostic execution.

Both commercial branches inherit directly from this package on `main`:
- `edition/software-pro`      -> macOS native Pro edition (entitlements, model manager,
                                 smart privacy router, Oops Guard, Safe Form, Quick Clip)
- `edition/hardware-companion` -> Reflex Puck (physical E-Stop/knob/LED companion) and
                                 Reflex Dock (HDMI/UVC KVM ScreenSource + USB-HID Actuator)
"""

from .events import (
    CompanionInput,
    CompanionInputEvent,
    EmergencyBrake,
    ReflexState,
    StateEvent,
    StateEventBus,
)
from .interfaces import ActionActuator, ConfirmationProvider, ScreenSource
from .privacy import DEFAULT_PRIVACY_POLICIES, PrivacyDecision, PrivacyPolicy, evaluate_app_policy

__all__ = [
    "ActionActuator",
    "CompanionInput",
    "CompanionInputEvent",
    "ConfirmationProvider",
    "DEFAULT_PRIVACY_POLICIES",
    "EmergencyBrake",
    "PrivacyDecision",
    "PrivacyPolicy",
    "ReflexState",
    "ScreenSource",
    "StateEvent",
    "StateEventBus",
    "evaluate_app_policy",
]
