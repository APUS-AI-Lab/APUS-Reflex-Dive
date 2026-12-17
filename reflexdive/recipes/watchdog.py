"""Recipe 1: Universal background screen Watchdog (`rdive watch`).

Silently watches ANY background macOS window without stealing focus.
Static frames are skipped locally in <2 ms; visual changes trigger a single
APUS-Reflex pass to check the user's condition and optionally click a safe button.
"""

from __future__ import annotations

import io
import os
import stat
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PIL import Image, ImageChops

from ..client.reflex import ReflexClient
from ..config import Config
from ..engine.loop import resolve_target_window
from ..engine.perception import PerceptionSession
from ..mac.capture import frame_diff_score
from ..mac.ocr import extract_ocr_candidates
from ..mac.overlay import notify_macos, show_point_overlay, speak_macos
from ..types import Candidate, CapturedFrame, SafetyVerdict

MAX_VERIFY_BYTES = 32 * 1024 * 1024
_TEMP_SUFFIXES = {".part", ".partial", ".tmp", ".crdownload", ".download", ".inprogress"}
_IMAGE_FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG"}
_OFFICE_PARTS = {".pptx": "ppt/presentation.xml", ".xlsx": "xl/workbook.xml", ".docx": "word/document.xml"}


def _complete(data: bytes, suffix: str) -> bool:
    """Validate local container integrity only. Never send the file to a model."""
    if suffix in _IMAGE_FORMATS:
        with Image.open(io.BytesIO(data), formats=[_IMAGE_FORMATS[suffix]]) as image:
            if image.width * image.height > 16_000_000:
                return False
            image.verify()
        with Image.open(io.BytesIO(data), formats=[_IMAGE_FORMATS[suffix]]) as image:
            image.load()
        return True
    if suffix == ".pdf":
        if not (data.startswith(b"%PDF-") and data.rstrip().endswith(b"%%EOF")):
            return False
        import Quartz as Q

        provider = Q.CGDataProviderCreateWithData(None, data, len(data), None)
        pdf = Q.CGPDFDocumentCreateWithProvider(provider)
        return bool(pdf and Q.CGPDFDocumentGetNumberOfPages(pdf) and Q.CGPDFDocumentGetPage(pdf, 1))
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > 2000 or sum(i.file_size for i in entries) > MAX_VERIFY_BYTES:
            return False
        if suffix in _OFFICE_PARTS and not {"[Content_Types].xml", _OFFICE_PARTS[suffix]} <= set(
            archive.namelist()
        ):
            return False
        return archive.testzip() is None


def _signature(info: os.stat_result) -> tuple[int, ...]:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


@dataclass
class _ExportCheck:
    reason: str
    signature: tuple[int, ...] | None = None
    unsupported: bool = False

    def unchanged(self, path: Path) -> bool:
        try:
            return _signature(path.lstat()) == self.signature
        except OSError:
            return False


def _check_export(path: Path, baseline: tuple[int, ...] | None) -> _ExportCheck:
    """Require the same regular file through two samples and a bounded read."""
    suffix = path.suffix.lower()
    if suffix in _TEMP_SUFFIXES:
        return _ExportCheck("Temporary export")
    try:
        info = path.lstat()
        signature = _signature(info)
        if not stat.S_ISREG(info.st_mode) or not info.st_size or signature == baseline:
            return _ExportCheck("No new nonempty regular file")
        time.sleep(0.5)
        if _signature(path.lstat()) != signature:
            return _ExportCheck("Export still changing")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as file:
            if _signature(os.fstat(fd)) != signature:
                return _ExportCheck("Export replaced")
            if info.st_size > MAX_VERIFY_BYTES or suffix not in {
                *_IMAGE_FORMATS,
                *_OFFICE_PARTS,
                ".pdf",
                ".zip",
            }:
                file.read(1)
                return _ExportCheck(
                    "Stable and readable, format unverified (unsupported or exceeds 32 MiB)", unsupported=True
                )
            data = file.read(MAX_VERIFY_BYTES + 1)
            if len(data) != info.st_size or not _complete(data, suffix):
                return _ExportCheck("Incomplete or invalid export")
            if _signature(os.fstat(fd)) != signature or _signature(path.lstat()) != signature:
                return _ExportCheck("Export changed during verification")
    except (
        OSError,
        ValueError,
        EOFError,
        RuntimeError,
        SyntaxError,
        zipfile.BadZipFile,
        Image.DecompressionBombError,
    ):
        return _ExportCheck("Export missing, unreadable or incomplete")
    return _ExportCheck("Verified local export", signature)


@dataclass
class WatchResult:
    triggered: bool
    trigger_prob: float
    checks: int
    skipped_static: int
    reflex_ms: float
    action_taken: bool = False
    action_method: str = ""
    target: Candidate | None = None
    safety: SafetyVerdict | None = None
    failed: bool = False
    file_verified: bool = False
    reason: str = ""


def run_watch(
    client: ReflexClient,
    cfg: Config,
    *,
    condition: str,
    verify_file: Path | str | None = None,
    failure_text: str = "",
    notify_fn: Callable[..., None] | None = None,
    window_query: str | None = None,
    then_action: str = "",
    interval: float = 1.5,
    threshold: float = 0.70,
    min_diff: float = 0.008,
    once: bool = False,
    max_checks: int = 0,
    notify: bool = True,
    speak: bool = False,
    show_halo: bool = True,
    dry_run: bool = False,
    allow_mouse: bool | None = None,
    log: Callable[[str], None] = print,
) -> WatchResult:
    path = Path(verify_file).expanduser().absolute() if verify_file is not None else None
    baseline = None
    if path is not None:
        try:
            baseline = _signature(path.lstat())
        except FileNotFoundError:
            pass
    failure_label = " ".join(failure_text.casefold().split())
    send_notice = notify_fn or notify_macos
    reason = ""
    window = resolve_target_window(window_query)
    label = window.display_label if window else "Primary Display"
    log(f"[watch] Watching {label!r} until: {condition!r}")
    if then_action:
        log(f"[watch] Safe follow-up action on trigger: {then_action!r}")

    prev_frame: CapturedFrame | None = None
    checks = 0
    skipped_static = 0
    consecutive_skips = 0
    last_prob = 0.0
    last_ms = 0.0

    def check_failure(frame: CapturedFrame) -> WatchResult | None:
        try:
            labels = extract_ocr_candidates(frame, accurate=True)
        except Exception as exc:
            log(f"[watch] Failure OCR unavailable ({type(exc).__name__})")
            labels = []
        if not labels:
            return WatchResult(
                False, 0, checks, skipped_static, last_ms, failed=True, reason="Failure check unavailable"
            )
        if any(" ".join(c.label.casefold().split()) == failure_label for c in labels):
            message = f"Failure detected: {failure_text}"
            if notify:
                send_notice("APUS Reflex Watchdog", message, subtitle=label)
            if speak:
                speak_macos(message)
            return WatchResult(False, 0, checks, skipped_static, last_ms, failed=True, reason=message)
        return None

    with PerceptionSession(
        window, cfg, once=once, candidates=bool(then_action), log=log, ordered=False
    ) as session:
        while True:
            snap = session.capture()
            signal_frame = snap.frame
            if session.discontinuous:
                prev_frame = None
            diff = frame_diff_score(
                prev_frame.image if prev_frame else None, snap.frame.image, color=session.active
            )
            if prev_frame is not None and diff < min_diff and consecutive_skips < 4 and not once:
                skipped_static += 1
                consecutive_skips += 1
                time.sleep(interval)
                continue
            session.enrich(snap, force=consecutive_skips == 4)
            consecutive_skips = 0

            checks += 1
            if failure_label and (failure := check_failure(snap.frame)):
                return failure
            _, prob, target, conf, risk_prob, resp = client.decide_watch(
                frame=snap.frame,
                condition=condition,
                prev_frame=prev_frame,
                auto_action=then_action,
                candidates=snap.candidates if then_action else None,
            )
            last_prob = prob
            last_ms = resp.latency_ms
            is_hit = prob >= threshold
            export = None
            if is_hit and path is not None:
                export = _check_export(path, baseline)
                reason = export.reason
                is_hit = export.signature is not None
                log(f"[watch] {reason}")
                if export.unsupported:
                    return WatchResult(
                        False, prob, checks, skipped_static, last_ms, failed=True, reason=reason
                    )
            if is_hit and failure_label:
                fresh = session.capture().frame
                if failure := check_failure(fresh):
                    return failure
                previous = snap.frame
                if (
                    fresh.window != previous.window
                    or fresh.image.size != previous.image.size
                    or fresh.image.mode != previous.image.mode
                    or any(
                        hi > 2 for _, hi in ImageChops.difference(fresh.image, previous.image).getextrema()
                    )
                ):
                    is_hit, reason = False, "Screen changed during verification"
            if is_hit and export and path is not None and not export.unchanged(path):
                is_hit, reason = False, "Export changed before confirmation"
            log(
                f"[watch #{checks}] triggered={is_hit} (p={prob:.3f}, diff={diff:.3f}, "
                f"reflex={resp.latency_ms:.0f}ms)"
            )

            if is_hit:
                action_taken = False
                action_method = ""
                verdict: SafetyVerdict | None = None

                if then_action and target is not None and conf >= 0.50:
                    action_taken, action_method, verdict = session.click(
                        snap.frame,
                        target,
                        risk_prob=risk_prob,
                        action_text=then_action,
                        dry_run=dry_run,
                        allow_mouse=allow_mouse,
                    )
                    log(
                        f"[watch] Follow-up target={target.label!r} ({target.cid}, conf={conf:.2f}) "
                        f"-> safety={verdict.level} taken={action_taken} ({action_method})"
                    )
                    if show_halo:
                        color = "green" if action_taken else ("amber" if verdict.level == "yellow" else "red")
                        show_point_overlay(
                            target.global_rect,
                            label=f"Watch: {target.label or target.cid}",
                            seconds=3.5,
                            color=color,
                        )

                if notify:
                    msg = f"Matched: {condition}"
                    if action_taken and target is not None:
                        msg += f" -> Clicked {target.label or target.cid}"
                    elif verdict is not None and not verdict.allowed:
                        msg += f" -> Safety brake ({verdict.level}): needs your confirmation"
                    send_notice("APUS Reflex Watchdog", msg, subtitle=label)
                if speak:
                    speak_macos(f"Watchdog triggered: {condition}")

                return WatchResult(
                    triggered=True,
                    trigger_prob=prob,
                    checks=checks,
                    skipped_static=skipped_static,
                    reflex_ms=resp.latency_ms,
                    action_taken=action_taken,
                    action_method=action_method,
                    target=target,
                    safety=verdict,
                    file_verified=path is not None,
                    reason=reason,
                )

            prev_frame = signal_frame
            if once or (max_checks > 0 and checks >= max_checks):
                return WatchResult(
                    triggered=False,
                    trigger_prob=last_prob,
                    checks=checks,
                    skipped_static=skipped_static,
                    reflex_ms=last_ms,
                    reason=reason,
                )
            time.sleep(interval)
