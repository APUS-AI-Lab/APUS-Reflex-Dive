"""Core execution contracts, event bus, and privacy policy primitives for APUS Reflex SkyDive."""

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
