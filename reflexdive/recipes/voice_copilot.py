"""Recipe 2: Hands-free background Voice Copilot (`rdive voice`).

Flow:
  Local ONNX Whisper (offline)
    -> Reflex speech gate (addressed + complete + intent in ONE pass)
    -> Reflex target + safety gate over AX/OCR <=220 candidates (ONE pass)
    -> Silent background AXPress (zero focus steal!) OR Look & Point halo / Red safety brake.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..audio.stt import LocalWhisperSTT, record_utterance_vad
from ..client.reflex import ReflexClient
from ..config import Config
from ..engine.loop import execute_safe_click, frontmost_app_name, resolve_target_window, sense
from ..mac.overlay import notify_macos, show_point_overlay
from ..types import Candidate, SafetyVerdict


@dataclass
class VoiceTurnResult:
    transcript: str
    stt_ms: float
    addressed_prob: float
    complete_prob: float
    intent: str
    speech_gate_ms: float
    filtered: bool
    acted: bool = False
    action_method: str = ""
    target: Candidate | None = None
    target_conf: float = 0.0
    target_ms: float = 0.0
    already_done_prob: float = 0.0
    safety: SafetyVerdict | None = None


def handle_utterance(
    client: ReflexClient,
    cfg: Config,
    *,
    transcript: str,
    stt_ms: float = 0.0,
    window_query: str | None = None,
    addressed_threshold: float = 0.55,
    point_only: bool = False,
    show_halo: bool = True,
    dry_run: bool = False,
    allow_mouse: bool | None = None,
    log: Callable[[str], None] = print,
) -> VoiceTurnResult:
    window = resolve_target_window(window_query)
    target_desc = window.display_label if window else "Primary Display"
    frontmost = frontmost_app_name()

    # Step 1: Parallel speech gate (addressed + complete + intent)
    addressed, complete, intent, intent_conf, gate_resp = client.decide_speech(
        transcript=transcript,
        frontmost_app=frontmost,
        target_window=target_desc,
    )
    log(
        f"[voice] {transcript!r} -> addressed={addressed:.3f} complete={complete:.3f} "
        f"intent={intent} ({intent_conf:.2f}) [{gate_resp.latency_ms:.0f}ms]"
    )

    is_addressed = intent != "ignore" and (
        addressed >= addressed_threshold or (addressed >= 0.35 and intent_conf >= 0.90 and complete >= 0.85)
    )
    if not is_addressed:
        log("[voice] Filtered as background/non-assistant speech — screen untouched.")
        return VoiceTurnResult(
            transcript=transcript,
            stt_ms=stt_ms,
            addressed_prob=addressed,
            complete_prob=complete,
            intent=intent,
            speech_gate_ms=gate_resp.latency_ms,
            filtered=True,
        )

    # Step 2: Sense window + Reflex single-pass grounding & safety check
    snap = sense(window, max_edge=cfg.max_edge, use_ocr=cfg.use_ocr, collect_candidates=True)
    cand, conf, risk_prob, done_prob, target_resp = client.decide_target(
        frame=snap.frame,
        goal=transcript,
        candidates=snap.candidates,
        context=(
            f"Spoken voice command (ASR transcript, intent={intent}) while user works in {frontmost}. "
            "Tolerate minor speech-to-text homophones or phonetic near-matches when matching visible button labels."
        ),
    )
    log(
        f"[voice] Reflex target={cand.label if cand else None!r} "
        f"(cid={cand.cid if cand else 'NONE'}, conf={conf:.2f}, risk={risk_prob:.2f}, "
        f"done={done_prob:.2f}) [{target_resp.latency_ms:.0f}ms]"
    )

    if cand is None or conf < 0.40:
        return VoiceTurnResult(
            transcript=transcript,
            stt_ms=stt_ms,
            addressed_prob=addressed,
            complete_prob=complete,
            intent=intent,
            speech_gate_ms=gate_resp.latency_ms,
            filtered=False,
            acted=False,
            action_method="no_confident_target",
            target=cand,
            target_conf=conf,
            target_ms=target_resp.latency_ms,
            already_done_prob=done_prob,
        )

    # Look & Point only?
    if point_only or intent == "point_only":
        if show_halo:
            show_point_overlay(
                cand.global_rect,
                label=f"Here: {cand.label or cand.cid}",
                seconds=4.5,
                color="cyan",
            )
        return VoiceTurnResult(
            transcript=transcript,
            stt_ms=stt_ms,
            addressed_prob=addressed,
            complete_prob=complete,
            intent=intent,
            speech_gate_ms=gate_resp.latency_ms,
            filtered=False,
            acted=True,
            action_method="point_overlay",
            target=cand,
            target_conf=conf,
            target_ms=target_resp.latency_ms,
            already_done_prob=done_prob,
        )

    # Step 3: Safety gate + silent background click
    acted, method, verdict = execute_safe_click(
        cand,
        risk_prob=risk_prob,
        action_text=transcript,
        cfg=cfg,
        dry_run=dry_run,
        allow_mouse=allow_mouse,
    )
    if show_halo:
        color = "green" if acted else ("amber" if verdict.level == "yellow" else "red")
        badge = (
            f"Clicked: {cand.label or cand.cid}"
            if acted
            else f"BRAKE ({verdict.level}): {cand.label or cand.cid}"
        )
        show_point_overlay(cand.global_rect, label=badge, seconds=2.5 if acted else 4.0, color=color)

    if not verdict.allowed:
        log(f"[voice] SAFETY BRAKE ({verdict.level}): {verdict.reason}")
        notify_macos("APUS Reflex Safety Brake", verdict.reason, subtitle=target_desc)
    else:
        log(f"[voice] Executed cleanly ({method}) while keeping focus on {frontmost!r}.")

    return VoiceTurnResult(
        transcript=transcript,
        stt_ms=stt_ms,
        addressed_prob=addressed,
        complete_prob=complete,
        intent=intent,
        speech_gate_ms=gate_resp.latency_ms,
        filtered=False,
        acted=acted,
        action_method=method,
        target=cand,
        target_conf=conf,
        target_ms=target_resp.latency_ms,
        already_done_prob=done_prob,
        safety=verdict,
    )


def run_voice(
    client: ReflexClient,
    cfg: Config,
    *,
    window_query: str | None = None,
    wav_file: Path | str | None = None,
    text_override: str | None = None,
    loop: bool = False,
    point_only: bool = False,
    show_halo: bool = True,
    dry_run: bool = False,
    allow_mouse: bool | None = None,
    log: Callable[[str], None] = print,
) -> VoiceTurnResult:
    if text_override is not None:
        return handle_utterance(
            client,
            cfg,
            transcript=text_override,
            stt_ms=0.0,
            window_query=window_query,
            point_only=point_only,
            show_halo=show_halo,
            dry_run=dry_run,
            allow_mouse=allow_mouse,
            log=log,
        )

    stt = LocalWhisperSTT(cfg.speech_model)
    model_dir = stt.ensure_loaded()
    log(f"[voice] Loaded local ONNX Whisper from {model_dir}")

    if wav_file is not None:
        transcript = stt.transcribe_wav(wav_file)
        return handle_utterance(
            client,
            cfg,
            transcript=transcript,
            stt_ms=stt.last_ms,
            window_query=window_query,
            point_only=point_only,
            show_halo=show_halo,
            dry_run=dry_run,
            allow_mouse=allow_mouse,
            log=log,
        )

    last_result: VoiceTurnResult | None = None
    log("[voice] Listening on microphone (no wake word needed; Ctrl+C to stop)...")
    while True:
        pcm = record_utterance_vad()
        if pcm is None:
            if not loop:
                raise RuntimeError("No speech detected before timeout.")
            continue
        transcript = stt.transcribe_pcm(pcm)
        if not transcript:
            if not loop:
                raise RuntimeError("Speech could not be transcribed.")
            continue
        last_result = handle_utterance(
            client,
            cfg,
            transcript=transcript,
            stt_ms=stt.last_ms,
            window_query=window_query,
            point_only=point_only,
            show_halo=show_halo,
            dry_run=dry_run,
            allow_mouse=allow_mouse,
            log=log,
        )
        if not loop:
            return last_result
