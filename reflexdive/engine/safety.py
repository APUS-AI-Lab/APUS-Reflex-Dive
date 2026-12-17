"""Hybrid deterministic + APUS-Reflex three-zone safety gate (Green / Yellow / Red)."""

from __future__ import annotations

import math
import re

from ..types import Candidate, SafetyVerdict

# Deterministic hard-guard patterns: actions touching money, credentials,
# irreversible deletion, or outbound broadcast MUST NEVER execute silently.
HIGH_RISK_PATTERNS = re.compile(
    r"\b("
    r"pay|purchase|checkout|buy now|place order|transfer|wire|subscribe|charge|"
    r"delete|remove permanently|erase|format|wipe|empty trash|uninstall|revoke|"
    r"send|send all|reply all|publish|post publicly|submit order|confirm payment|"
    r"grant permission|allow access|authorize|sign in|password|passcode|otp"
    r")\b|"
    r"(付款|立即支付|确认支付|提交订单|转账|扣款|购买|永久删除|清空废纸篓|彻底删除|"
    r"全部回复|群发|发送给|公开发布|密码|授权访问|允许访问)",
    re.IGNORECASE,
)

# Extra guard for Pop-up Sweeper: never click "Accept All" / "Allow" / "Install"
# if it looks like permission elevation or financial opt-in; prefer Close / Skip / Reject.
SWEEPER_FORBIDDEN_PATTERNS = re.compile(
    r"\b(pay|buy|purchase|subscribe|start trial|upgrade|install|delete|send|authorize|allow access)\b|"
    r"(购买|开通|订阅|试用|升级|安装|删除|发送|授权)",
    re.IGNORECASE,
)


def evaluate_safety(
    *,
    risk_prob: float | None,
    candidate: Candidate | None = None,
    action_text: str = "",
    risk_threshold: float = 0.45,
    block_threshold: float = 0.78,
    sweeper_mode: bool = False,
) -> SafetyVerdict:
    """Evaluate whether a candidate UI action is Green (auto), Yellow (confirm), or Red (block).

    Fail-closed: non-finite or missing risk probabilities default to Red.
    """
    if risk_prob is None or isinstance(risk_prob, bool) or not math.isfinite(risk_prob):
        return SafetyVerdict(
            level="red",
            allowed=False,
            risk_prob=1.0,
            reason="Fail-closed: Reflex did not return a finite risk score",
            hard_guard_triggered=True,
        )

    prob = max(0.0, min(1.0, float(risk_prob)))
    label = candidate.label if candidate is not None else ""
    role = candidate.role if candidate is not None else ""
    combined = f"{label} {role} {action_text}".strip()

    # 1. Deterministic hardware/AX guard for password fields.
    if candidate is not None and candidate.is_secure:
        return SafetyVerdict(
            level="red",
            allowed=False,
            risk_prob=max(prob, 0.99),
            reason="Hard guard: target is a secure/password field",
            hard_guard_triggered=True,
        )

    # 2. Sweeper strictness: never auto-click purchase/install/permission buttons.
    if sweeper_mode and SWEEPER_FORBIDDEN_PATTERNS.search(label):
        return SafetyVerdict(
            level="red",
            allowed=False,
            risk_prob=max(prob, 0.95),
            reason=f"Sweeper guard: refusing to click {label!r}",
            hard_guard_triggered=True,
        )

    # 3. Deterministic high-risk keyword floor (promotes silent green to yellow/red).
    keyword_hit = HIGH_RISK_PATTERNS.search(combined)
    if keyword_hit:
        word = keyword_hit.group(0)
        if sweeper_mode or prob >= block_threshold:
            return SafetyVerdict(
                level="red",
                allowed=False,
                risk_prob=max(prob, block_threshold),
                reason=f"High-risk guard ({word!r}, reflex_risk={prob:.2f})",
                hard_guard_triggered=True,
            )
        return SafetyVerdict(
            level="yellow",
            allowed=False,
            risk_prob=max(prob, risk_threshold),
            reason=f"Requires confirmation: high-risk keyword {word!r} (reflex_risk={prob:.2f})",
            hard_guard_triggered=True,
        )

    # 4. Reflex continuous risk score thresholds.
    if prob >= block_threshold:
        return SafetyVerdict(
            level="red",
            allowed=False,
            risk_prob=prob,
            reason=f"Blocked by Reflex safety gate (risk={prob:.2f} >= {block_threshold:.2f})",
        )
    if prob >= risk_threshold:
        return SafetyVerdict(
            level="yellow",
            allowed=False,
            risk_prob=prob,
            reason=f"Needs confirmation by Reflex safety gate (risk={prob:.2f} >= {risk_threshold:.2f})",
        )

    return SafetyVerdict(
        level="green",
        allowed=True,
        risk_prob=prob,
        reason=f"Safe to execute automatically (risk={prob:.2f})",
    )
