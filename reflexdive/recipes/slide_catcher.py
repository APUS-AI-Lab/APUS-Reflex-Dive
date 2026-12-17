"""Recipe 5: Live Slide & Highlight Catcher (`rdive catch`).

Silently watches a meeting, lecture, livestream, or video window in the background.
When Reflex detects a new high-value slide, diagram, chart, code screen, or QR code,
it saves a clean PNG capture, runs local Apple Vision OCR, and appends a structured
entry into `<out>/notes.md`.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from PIL import ImageChops

from ..client.reflex import ReflexClient
from ..config import Config
from ..engine.loop import resolve_target_window
from ..engine.perception import PerceptionSession
from ..mac.capture import frame_diff_score
from ..mac.ocr import extract_ocr_candidates
from ..mac.overlay import notify_macos
from ..types import CapturedFrame

SAVE_CATEGORIES = {"slide", "chart_diagram", "qr_code", "code_demo", "summary"}


@dataclass
class CatchEntry:
    index: int
    image_path: Path
    category: str
    changed_prob: float
    value_prob: float
    reflex_ms: float
    ocr_lines: list[str]


@dataclass
class CatchResult:
    notes_path: Path
    saved: list[CatchEntry] = field(default_factory=list)
    checks: int = 0
    skipped_static: int = 0
    skipped_duplicate: int = 0
    ocr_gaps: int = 0


def _append_markdown_note(notes_path: Path, entry: CatchEntry, window_label: str) -> None:
    if not notes_path.exists():
        notes_path.write_text(
            f"# APUS Reflex Dive — Captured Highlights\n\n"
            f"- Source window: `{window_label}`\n"
            f"- Started: {dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n---\n\n",
            encoding="utf-8",
        )
    ts = dt.datetime.now().strftime("%H:%M:%S")
    lines = [
        f"## #{entry.index:02d} [{entry.category}] — {ts}",
        f"*(changed={entry.changed_prob:.2f}, value={entry.value_prob:.2f}, reflex={entry.reflex_ms:.0f}ms)*",
        "",
        f"![Slide {entry.index:02d}]({entry.image_path.name})",
        "",
    ]
    if entry.ocr_lines:
        lines.append("### Extracted Text (Apple Vision OCR)")
        for text in entry.ocr_lines[:20]:
            lines.append(f"- {text}")
        lines.append("")
    else:
        lines.append("*OCR unavailable — refer to the saved image.*")
    lines.append("---\n")
    with notes_path.open("a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def run_catch(
    client: ReflexClient,
    cfg: Config,
    *,
    window_query: str | None = None,
    out_dir: Path | str = "./captures",
    focus_hint: str = "",
    interval: float = 2.5,
    min_diff: float = 0.015,
    change_threshold: float = 0.60,
    value_threshold: float = 0.60,
    once: bool = False,
    max_checks: int = 0,
    max_seconds: float = 0,
    notify: bool = True,
    log: Callable[[str], None] = print,
) -> CatchResult:
    if not math.isfinite(max_seconds) or max_seconds < 0:
        raise ValueError("max_seconds must be a finite non-negative duration")
    window = resolve_target_window(window_query)
    label = window.display_label if window else "Primary Display"
    out = Path(out_dir).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    notes_path = out / "notes.md"

    log(f"[catch] Watching {label!r} -> archiving highlights into {out}")

    prev_saved: CapturedFrame | None = None
    prev_seen: CapturedFrame | None = None
    result = CatchResult(notes_path=notes_path)
    previews = {}
    deadline = time.monotonic() + max_seconds if max_seconds > 0 else None

    def pause() -> None:
        remaining = deadline - time.monotonic() if deadline is not None else interval
        time.sleep(max(0, min(interval, remaining)))

    with PerceptionSession(window, cfg, once=once, candidates=False, log=log, ordered=True) as session:
        while deadline is None or time.monotonic() < deadline:
            snap = session.capture()
            if session.discontinuous:
                prev_seen = None
                prev_saved = None
            diff = frame_diff_score(
                prev_seen.image if prev_seen else None, snap.frame.image, color=session.active
            )
            if prev_seen is not None and diff < min_diff and not once:
                result.skipped_static += 1
                pause()
                continue

            result.checks += 1
            changed_p, value_p, category, cat_conf, resp = client.decide_slide(
                curr_frame=snap.frame,
                prev_frame=prev_saved,
                focus_hint=focus_hint,
            )
            should_save = (
                changed_p >= change_threshold and value_p >= value_threshold and category in SAVE_CATEGORIES
            )
            if should_save:
                try:
                    ocr_cands = extract_ocr_candidates(snap.frame, accurate=True, max_items=40)
                    ocr_lines = [c.label for c in ocr_cands if c.label]
                except Exception as exc:
                    log(f"[catch] OCR failed ({type(exc).__name__})")
                    ocr_lines = []
                image = snap.frame.image
                # The stream and a fallback snapshot can round the same colors differently.
                # Require matching OCR too, so a small but important text change survives.
                key = (
                    (image.size, tuple(ocr_lines)) if ocr_lines else hashlib.sha256(image.tobytes()).digest()
                )
                preview = image.convert("RGB").resize((96, 64))
                previous = previews.setdefault(key, [])
                if any(
                    all(hi <= 2 for _, hi in ImageChops.difference(preview, old).getextrema())
                    for old in previous
                ):
                    result.skipped_duplicate += 1
                    should_save = False
                else:
                    previous.append(preview)
            log(
                f"[catch #{result.checks}] save={should_save} cat={category} ({cat_conf:.2f}) "
                f"changed={changed_p:.3f} value={value_p:.3f} diff={diff:.3f} [{resp.latency_ms:.0f}ms]"
            )

            if should_save:
                idx = len(result.saved) + 1
                stamp = dt.datetime.now().strftime("%H%M%S")
                img_path = out / f"slide_{idx:03d}_{category}_{stamp}.png"
                while img_path.exists():
                    idx += 1
                    img_path = out / f"slide_{idx:03d}_{category}_{stamp}.png"
                snap.frame.image.save(img_path, format="PNG")
                if not ocr_lines:
                    result.ocr_gaps += 1
                entry = CatchEntry(
                    index=idx,
                    image_path=img_path,
                    category=category,
                    changed_prob=changed_p,
                    value_prob=value_p,
                    reflex_ms=resp.latency_ms,
                    ocr_lines=ocr_lines,
                )
                _append_markdown_note(notes_path, entry, label)
                result.saved.append(entry)
                prev_saved = snap.frame
                log(f"[catch] Saved #{idx:02d} -> {img_path.name} ({len(ocr_lines)} OCR lines)")
                if notify:
                    notify_macos(
                        "APUS Reflex Slide Catcher",
                        f"Captured #{idx:02d} ({category}) -> {img_path.name}",
                        subtitle=label,
                        sound="",
                    )

            prev_seen = snap.frame
            if once or (max_checks > 0 and result.checks >= max_checks):
                break
            pause()
    return result
