"""Apple Vision Framework on-device OCR + AX/OCR candidate merger (<=220 options).

Runs natively on Apple Silicon GPU/Neural Engine via `pyobjc-framework-Vision`
with Chinese + English support and zero external model downloads.
"""

from __future__ import annotations

import io
from typing import Any

from ..types import Candidate, CapturedFrame, Rect


def _pil_to_cgimage(image: Any) -> Any:
    import Quartz as Q

    buf = io.BytesIO()
    image.convert("RGB").save(buf, format="PNG")
    raw = buf.getvalue()
    provider = Q.CGDataProviderCreateWithData(None, raw, len(raw), None)
    source = Q.CGImageSourceCreateWithDataProvider(provider, None)
    if source is None:
        return None
    return Q.CGImageSourceCreateImageAtIndex(source, 0, None)


def extract_ocr_candidates(
    frame: CapturedFrame,
    *,
    accurate: bool = True,
    max_items: int = 200,
) -> list[Candidate]:
    """Run Apple Vision OCR on a CapturedFrame and return top-left-aligned Candidates.

    Defaults to `accurate=True` because Apple Vision requires Accurate mode for
    high-precision CJK (zh-Hans / zh-Hant) recognition on Apple Silicon.
    """
    try:
        import Vision
    except Exception:
        return []

    cgimg = _pil_to_cgimage(frame.image)
    if cgimg is None:
        return []

    results: list[Candidate] = []
    request = Vision.VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLanguages_(["zh-Hans", "zh-Hant", "en-US"])
    request.setUsesLanguageCorrection_(True)
    request.setRecognitionLevel_(
        Vision.VNRequestTextRecognitionLevelAccurate
        if accurate
        else Vision.VNRequestTextRecognitionLevelFast
    )

    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cgimg, None)
    ok, _err = handler.performRequests_error_([request], None)
    if not ok:
        return []

    observations = request.results() or []
    bw = max(1.0, frame.bounds.w)
    bh = max(1.0, frame.bounds.h)

    for obs in observations[:max_items]:
        top = obs.topCandidates_(1)
        if not top:
            continue
        text = str(top[0].string() or "").strip()
        if not text:
            continue
        # Vision boundingBox uses normalized [0..1] coordinates with BOTTOM-LEFT origin.
        bb = obs.boundingBox()
        lx = float(bb.origin.x) * bw
        ly = (1.0 - float(bb.origin.y) - float(bb.size.height)) * bh
        lw = max(8.0, float(bb.size.width) * bw)
        lh = max(8.0, float(bb.size.height) * bh)
        local_rect = Rect(max(0.0, lx), max(0.0, ly), lw, lh)
        global_rect = Rect(frame.bounds.x + local_rect.x, frame.bounds.y + local_rect.y, lw, lh)
        nx = max(0, min(1000, int(round((local_rect.cx / bw) * 1000))))
        ny = max(0, min(1000, int(round((local_rect.cy / bh) * 1000))))

        idx = len(results)
        results.append(
            Candidate(
                cid=f"ocr{idx}",
                index=idx,
                label=text[:100],
                role="VisibleText",
                source="ocr",
                local_rect=local_rect,
                global_rect=global_rect,
                norm_x=nx,
                norm_y=ny,
                ax_ref=None,
                is_secure=False,
            )
        )
    return results


def merge_candidates(
    ax_candidates: list[Candidate],
    ocr_candidates: list[Candidate],
    *,
    max_total: int = 220,
) -> list[Candidate]:
    """Merge AX controls and Vision OCR regions into a clean <=220 candidate table.

    - Preserves all AX candidates first (so silent background `AXPress` works).
    - Enriches unlabeled AX controls when an OCR box falls inside their rectangle.
    - Appends non-overlapping OCR elements (e.g. Web/Canvas/Video "Skip Ad" buttons).
    """
    merged: list[Candidate] = []
    for c in ax_candidates:
        merged.append(
            Candidate(
                cid=c.cid,
                index=c.index,
                label=c.label,
                role=c.role,
                source=c.source,
                local_rect=c.local_rect,
                global_rect=c.global_rect,
                norm_x=c.norm_x,
                norm_y=c.norm_y,
                ax_ref=c.ax_ref,
                is_secure=c.is_secure,
            )
        )

    _NON_ABSORBING_ROLES = {
        "Group",
        "WebArea",
        "ScrollArea",
        "SplitGroup",
        "Toolbar",
        "List",
        "Table",
        "Outline",
        "LayoutArea",
        "GenericContainer",
        "Document",
        "Row",
        "Cell",
    }

    for ocr in ocr_candidates:
        matched_ax = None
        for ax_c in merged:
            if ax_c.source == "ocr":
                continue
            if ax_c.role in _NON_ABSORBING_ROLES or ax_c.role.startswith("Landmark"):
                continue
            if ax_c.local_rect.h > 140 or ax_c.local_rect.w > 640:
                continue
            if ax_c.local_rect.contains(ocr.local_rect.cx, ocr.local_rect.cy):
                matched_ax = ax_c
                break
        if matched_ax is not None:
            if not matched_ax.label:
                matched_ax.label = ocr.label
                matched_ax.source = "merged"
            continue
        if len(merged) >= max_total:
            break
        merged.append(ocr)

    # Re-index cleanly c0..c{N-1}
    trimmed = merged[:max_total]
    for i, item in enumerate(trimmed):
        item.cid = f"c{i}"
        item.index = i
    return trimmed
