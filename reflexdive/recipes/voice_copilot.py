"""Voice Copilot. Local transcription and interruption, then gated Point or Do."""

from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from typing import Callable

from ..audio.stt import LocalWhisperSTT, record_utterance_vad
from ..client.reflex import ReflexClient
from ..config import Config
from ..engine.loop import resolve_target_window, sense
from ..engine.session import TaskSession, TaskStopped
from ..engine.task_window import public_candidates
from ..mac.capture import desktop_available
from ..mac.overlay import show_point_overlay
from ..types import Candidate, SafetyVerdict, WindowInfo
from .dual_brain import DoResult, run_do

# Keep control words local. "Click Stop Video" and "stop when done" are not stops.
_STOP = re.compile(
    r"(?:(?:please )?(?:stop(?: now| listening| it)?|cancel(?: that| it)?|pause|wait|never mind|hold on)"
    r"|(?:请|先)?(?:停(?:止|下|一下|下来|止执行|止任务)?|等(?:等|一下)|取消(?:任务)?|暂停|算了|别(?:动|点|点击|发送|操作|执行)?))"
)
_POINT = re.compile(
    r"只(?:看|指|标|显示|告诉|展示)|指给我看|仅(?:看|标|显示)|"
    r"\b(?:just|only) (?:show|point|highlight|look)|\bpoint (?:to|out)\b|\bshow me where\b"
)
_CORRECTION = re.compile(
    r"改口|改成|改为|不对|别(?:点|操作|发送)|不要|先等等|等一下|"
    r"\b(?:actually|instead|wait|never mind|i meant|do not|don['’]t)\b"
)
_UNFINISHED = re.compile(
    r"(?:然后|接着|再把|再点|再去|帮我|请把|点击|这个|那个|并且|并|改成|改为|"
    r"\b(?:and|then|after|before|next to|the|to|for|of|until|click|open|type|search for|"
    r"(?:for|during|in) the (?:year|month|quarter)|(?:click|open|select|press) (?:it|this|that)))$"
)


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
    task: DoResult | None = None


def _normalized(transcript: str) -> str:
    return " ".join(transcript.casefold().split()).strip(" ,.!?:;…，。！？、：；")


def _authorize_voice_window(
    session: TaskSession, cfg: Config, window_query: str | None, *, write: bool = False
) -> WindowInfo:
    # Switching tabs may change title-based policy without changing the window ID.
    session.check()
    if session.target is not None:
        session.authorize(session.target, cfg, write=write)
        window_query = str(session.target.window_id)
    window = resolve_target_window(window_query)
    if window is None:
        raise TaskStopped("Select a visible target window")
    session.authorize(window, cfg, write=write)
    return window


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
    session: TaskSession | None = None,
    max_turns: int = 4,
    force_planner: bool = False,
    foreground: bool = False,
) -> VoiceTurnResult:
    session = session or TaskSession(max_turns)
    start = time.monotonic()
    result = VoiceTurnResult(transcript, stt_ms, 0, 0, "ignore", 0, filtered=True)

    def finish(status: str, notes: str) -> VoiceTurnResult:
        session.finish(status, notes)
        status, notes = session.status, session.notes
        result.task = DoResult(
            completed=status == "completed",
            used_slow_planner=False,
            status=status,
            notes=notes,
            turns=session.turns,
            total_ms=(time.monotonic() - start) * 1000,
            acted=result.acted,
            action_method=result.action_method,
            target=result.target,
            target_conf=result.target_conf,
        )
        log(f"[voice] {status} — {notes}")
        return result

    def authorize(*, write: bool = False) -> WindowInfo:
        return _authorize_voice_window(session, cfg, window_query, write=write)

    try:
        text = _normalized(transcript)
        if _STOP.fullmatch(text):
            session.cancel()
            return finish("cancelled", session.notes)
        session.check()
        point_only = point_only or bool(_POINT.search(text))
        if not text or (not point_only and (_UNFINISHED.search(text) or _CORRECTION.search(text))):
            return finish("paused", "Please repeat the complete instruction with one clear target.")

        window = authorize()
        # Send no frame, document title or unrelated foreground application to the speech gate.
        addressed, complete, intent, confidence, response = client.decide_speech(
            transcript=transcript,
            target_window=window.app_name,
        )
        session.check()
        result.addressed_prob = addressed
        result.complete_prob = complete
        result.intent = intent
        result.speech_gate_ms = response.latency_ms
        log(
            f"[voice] addressed={addressed:.3f} complete={complete:.3f} intent={intent} [{response.latency_ms:.0f}ms]"
        )
        if not all(math.isfinite(p) and 0 <= p <= 1 for p in (addressed, complete, confidence)):
            return finish("paused", "Speech confidence was invalid. Please repeat the command.")
        if intent == "ignore" or not (
            addressed >= addressed_threshold or (addressed >= 0.35 and confidence >= 0.90)
        ):
            return finish("filtered", "Background speech ignored.")
        if complete < 0.85 or confidence < 0.40:
            return finish("paused", "Please repeat the complete instruction.")
        point_only = point_only or intent == "point_only"
        if not point_only and intent not in {"click_ui", "dismiss_popup", "drive_ui"}:
            return finish("paused", "Please specify an action or ask to point to a target.")

        window = authorize(write=not point_only)
        result.filtered = False
        if not point_only:
            task = run_do(
                client,
                cfg,
                goal=transcript,
                window_query=str(window.window_id),
                max_turns=session.max_turns,
                show_halo=show_halo,
                dry_run=dry_run,
                allow_mouse=allow_mouse,
                force_planner=force_planner,
                foreground=foreground,
                session=session,
                log=log,
            )
            result.task = task
            result.acted = task.acted
            result.action_method = task.action_method
            result.target = task.target
            result.target_conf = task.target_conf
            result.target_ms = task.total_ms
            result.safety = task.safety
            session.finish(task.status, task.notes)
            return result

        # Point is read-only, even with force_planner and mouse authorization.
        snap = sense(window, max_edge=cfg.max_edge, use_ocr=cfg.use_ocr, collect_candidates=True)
        session.authorize(snap.frame.window, cfg)
        if snap.frame.window != window or authorize() != window:
            return finish("paused", "Target window changed while capturing.")
        candidates = [
            c
            for c in public_candidates(snap.candidates)
            if not c.is_secure and window.bounds.contains(c.global_rect.cx, c.global_rect.cy)
        ]
        if not candidates:
            return finish("paused", "No visible target to point to.")
        cand, conf, _, done, target_resp = client.decide_target(
            frame=snap.frame,
            goal=transcript,
            candidates=candidates,
            context="Point to the requested on-screen target without taking any action.",
        )
        if authorize() != window:
            return finish("paused", "Target window changed during identification.")
        result.target = cand
        result.target_conf = conf
        result.target_ms = target_resp.latency_ms
        result.already_done_prob = done
        if cand is None or cand not in candidates or not 0.4 <= conf <= 1:
            result.action_method = "no_confident_target"
            return finish("paused", "Please identify the target more precisely.")
        if show_halo:
            with session.dispatch():
                show_point_overlay(
                    cand.global_rect, label=f"Here: {cand.label or cand.cid}", seconds=4.5, color="cyan"
                )
            result.acted = True
            result.action_method = "point_overlay"
        else:
            result.action_method = "point_target"
        return finish("completed", "Target identified without clicking.")
    except TaskStopped as exc:
        return finish(exc.status, str(exc))
    except PermissionError:
        return finish("blocked", "Window access denied.")
    except RuntimeError as exc:
        return finish("paused", f"Voice processing failed ({type(exc).__name__}).")


class _VoiceCommand(TaskSession):
    """One cancellable utterance, also stopped when its listener is cancelled."""

    def __init__(self, listener: TaskSession):
        super().__init__(listener.max_turns)
        self.listener = listener
        self.target = listener.target

    def bind(self, window: WindowInfo | None) -> None:
        # An utterance may replace a goal, never the explicitly selected window.
        self.listener.bind(window)
        super().bind(window)

    def cancelled(self) -> bool:
        return self.listener.cancelled() or super().cancelled()


def _listening_stopped(session: TaskSession) -> bool:
    if not session.cancelled() and not desktop_available():
        session.cancel()
    return session.cancelled()


def _listen(
    stt: LocalWhisperSTT,
    listener: TaskSession,
    turn: Callable[[str, float, TaskSession], VoiceTurnResult],
    check_source: Callable[[TaskSession], bool],
    log: Callable[[str], None],
) -> VoiceTurnResult:
    # One worker avoids concurrent model calls and competing inputs. Keep only the latest request.
    requests: Queue[tuple[str, float, TaskSession] | None] = Queue(maxsize=1)

    def work() -> None:
        while (item := requests.get()) is not None:
            text, elapsed, command = item
            if command.cancelled():
                continue
            try:
                turn(text, elapsed, command)
            except Exception as exc:
                command.finish("paused", "Voice command failed.")
                log(f"[voice] {type(exc).__name__} — command paused.")

    def replace(item: tuple[str, float, TaskSession] | None) -> None:
        try:
            requests.get_nowait()
        except Empty:
            pass
        requests.put_nowait(item)

    active = None

    def onset():
        if active:
            active.cancel()
        check_source(recording)

    Thread(target=work, name="rdive-voice", daemon=True).start()
    try:
        while not _listening_stopped(listener):
            recording = _VoiceCommand(listener)
            pcm = record_utterance_vad(
                wait_timeout=1.0,
                cancelled=lambda: _listening_stopped(listener),
                on_speech_start=onset,
            )
            if _listening_stopped(listener):
                break
            if pcm is None:
                continue
            # Also cancel on a completed recording from a source with no onset notification.
            if active and not active.cancelled():
                active.cancel()
            if _listening_stopped(listener):
                break
            # Local stop words remain available even if this utterance may not leave the device.
            allowed = check_source(recording)
            text = stt.transcribe_pcm(pcm)
            if _listening_stopped(listener):
                break
            if not text:
                continue
            if _STOP.fullmatch(_normalized(text)):
                return turn(text, stt.last_ms, listener)
            if not allowed:
                log(f"[voice] {recording.status} — {recording.notes}")
                continue
            active = recording
            replace((text, stt.last_ms, active))
        return turn("", 0, listener)
    finally:
        if active:
            active.cancel()
        replace(None)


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
    session: TaskSession | None = None,
    max_turns: int = 4,
    force_planner: bool = False,
    foreground: bool = False,
) -> VoiceTurnResult:
    session = session or TaskSession(max_turns)

    def turn(text: str, elapsed: float, command: TaskSession) -> VoiceTurnResult:
        return handle_utterance(
            client,
            cfg,
            transcript=text,
            stt_ms=elapsed,
            window_query=window_query,
            point_only=point_only,
            show_halo=show_halo,
            dry_run=dry_run,
            allow_mouse=allow_mouse,
            log=log,
            session=command,
            max_turns=command.max_turns,
            force_planner=force_planner,
            foreground=foreground,
        )

    def stopped():
        return session.cancelled() if wav_file is not None else _listening_stopped(session)

    def check_source(command: TaskSession) -> bool:
        try:
            _authorize_voice_window(command, cfg, window_query)
            return True
        except TaskStopped as exc:
            command.finish(exc.status, str(exc))
        except PermissionError:
            command.finish("blocked", "Window access denied.")
        except RuntimeError:
            command.finish("paused", "Selected window is no longer available")
        return False

    if text_override is not None:
        return turn(text_override, 0, session)
    if stopped():
        return turn("", 0, session)
    # Pin a CLI listener's target before model loading. A bound loop checks each utterance.
    if (session.target is None or not loop) and not check_source(session):
        return turn("", 0, session)
    stt = LocalWhisperSTT(cfg.speech_model)
    stt.ensure_loaded()
    if stopped():
        return turn("", 0, session)
    log("[voice] Local ONNX Whisper ready.")
    if wav_file is not None:
        if stopped():
            return turn("", 0, session)
        transcript = stt.transcribe_wav(wav_file)
    else:
        log("[voice] Listening on microphone (Ctrl+C to stop)...")
        if stopped():
            return turn("", 0, session)
        if loop:
            return _listen(stt, session, turn, check_source, log)
        pcm = record_utterance_vad(
            cancelled=lambda: _listening_stopped(session), on_speech_start=lambda: check_source(session)
        )
        if stopped() or not check_source(session):
            return turn("", 0, session)
        if pcm is None:
            raise RuntimeError("No speech detected before timeout.")
        transcript = stt.transcribe_pcm(pcm)
    if stopped():
        return turn("", 0, session)
    if not transcript and wav_file is None:
        raise RuntimeError("Speech could not be transcribed.")
    return turn(transcript, stt.last_ms, session)
