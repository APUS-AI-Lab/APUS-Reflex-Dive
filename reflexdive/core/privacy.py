"""App-level Privacy & Anti-Detection Policy Engine.

Addresses two top real-world Skydive complaints on macOS:
1. Privacy leakage on password managers, banking portals, and private messengers.
2. App anti-automation / session-kick risk (e.g., WeChat macOS auto-logout when software
   automation pokes its accessibility tree).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Mapping

from ..types import WindowInfo


class PrivacyPolicy(str, Enum):
    """Per-app control policy."""

    ALLOW = "allow"  # Capture + act + remote/cloud permitted
    LOCAL_ONLY = "local_only"  # Capture + act allowed, MUST stay on local MLX (never cloud)
    READ_ONLY = "read_only"  # Capture/observe allowed (local only), NEVER inject clicks/text
    EXCLUDE = "exclude"  # Never capture, never inspect, never touch


# Sensible built-in defaults (case-insensitive substring match against app_name / bundle_id / title).
DEFAULT_PRIVACY_POLICIES: dict[str, PrivacyPolicy] = {
    "1password": PrivacyPolicy.EXCLUDE,
    "keychain access": PrivacyPolicy.EXCLUDE,
    "bitwarden": PrivacyPolicy.EXCLUDE,
    "keepassxc": PrivacyPolicy.EXCLUDE,
    "passwords": PrivacyPolicy.EXCLUDE,
    "wechat": PrivacyPolicy.READ_ONLY,
    "微信": PrivacyPolicy.READ_ONLY,
    "alipay": PrivacyPolicy.READ_ONLY,
    "支付宝": PrivacyPolicy.READ_ONLY,
    "bank": PrivacyPolicy.LOCAL_ONLY,
    "银行": PrivacyPolicy.LOCAL_ONLY,
}


@dataclass(frozen=True)
class PrivacyDecision:
    policy: PrivacyPolicy
    capture_allowed: bool
    act_allowed: bool
    remote_allowed: bool
    matched_rule: str
    reason: str


def _parse_policy(raw: PrivacyPolicy | str) -> PrivacyPolicy:
    if isinstance(raw, PrivacyPolicy):
        return raw
    norm = str(raw).strip().lower()
    for member in PrivacyPolicy:
        if member.value == norm:
            return member
    return PrivacyPolicy.EXCLUDE  # fail-closed on invalid policy name


def evaluate_app_policy(
    window: WindowInfo | None,
    custom_rules: Mapping[str, PrivacyPolicy | str] | None = None,
    *,
    include_defaults: bool = True,
) -> PrivacyDecision:
    """Resolve the strictest matching privacy policy for a target window."""
    if window is None:
        return PrivacyDecision(
            policy=PrivacyPolicy.ALLOW,
            capture_allowed=True,
            act_allowed=True,
            remote_allowed=True,
            matched_rule="",
            reason="Full display capture (no app-specific restriction)",
        )

    haystack = f"{window.app_name} {window.bundle_id} {window.title}".lower()
    rules: dict[str, PrivacyPolicy] = {}
    if include_defaults:
        rules.update(DEFAULT_PRIVACY_POLICIES)
    if custom_rules:
        for pattern, pol in custom_rules.items():
            key = str(pattern).strip().lower()
            if key:
                rules[key] = _parse_policy(pol)

    # Custom overrides win if exact key exists; otherwise pick strictest matching rule.
    severity = {
        PrivacyPolicy.ALLOW: 0,
        PrivacyPolicy.LOCAL_ONLY: 1,
        PrivacyPolicy.READ_ONLY: 2,
        PrivacyPolicy.EXCLUDE: 3,
    }
    matched_key = ""
    matched_policy = PrivacyPolicy.ALLOW
    custom_lower = {k.strip().lower() for k in (custom_rules or {})}

    for pattern, pol in rules.items():
        if pattern in haystack:
            # Explicit custom rule overrides default for the same key; otherwise take strictest.
            if pattern in custom_lower and matched_key not in custom_lower:
                matched_key = pattern
                matched_policy = pol
            elif severity[pol] > severity[matched_policy] or not matched_key:
                matched_key = pattern
                matched_policy = pol

    if matched_policy == PrivacyPolicy.EXCLUDE:
        return PrivacyDecision(
            policy=PrivacyPolicy.EXCLUDE,
            capture_allowed=False,
            act_allowed=False,
            remote_allowed=False,
            matched_rule=matched_key,
            reason=f"Privacy policy EXCLUDE matched {matched_key!r}: screen capture and actions disabled",
        )
    if matched_policy == PrivacyPolicy.READ_ONLY:
        return PrivacyDecision(
            policy=PrivacyPolicy.READ_ONLY,
            capture_allowed=True,
            act_allowed=False,
            remote_allowed=False,
            matched_rule=matched_key,
            reason=f"Privacy/Anti-Detection policy READ_ONLY matched {matched_key!r}: local observe only, clicks blocked",
        )
    if matched_policy == PrivacyPolicy.LOCAL_ONLY:
        return PrivacyDecision(
            policy=PrivacyPolicy.LOCAL_ONLY,
            capture_allowed=True,
            act_allowed=True,
            remote_allowed=False,
            matched_rule=matched_key,
            reason=f"Privacy policy LOCAL_ONLY matched {matched_key!r}: inference forced to local MLX",
        )
    return PrivacyDecision(
        policy=PrivacyPolicy.ALLOW,
        capture_allowed=True,
        act_allowed=True,
        remote_allowed=True,
        matched_rule=matched_key,
        reason="Allowed",
    )
