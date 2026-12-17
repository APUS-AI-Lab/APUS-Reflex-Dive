"""Per-session OCR reuse. Never retain mutable candidates or Accessibility handles."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import NamedTuple

from PIL import Image, ImageChops

from ..mac.ocr import extract_ocr_candidates
from ..types import Candidate, CapturedFrame, Rect

_BAND = 32  # image pixels, with an extra band of context on either side
_MAX_ITEMS = 120  # Conservative partial-update limit; dense screens use full Vision.


class _Text(NamedTuple):
    label: str
    box: Rect


def _candidate(item: _Text, i: int, bounds: Rect) -> Candidate:
    r = item.box
    return Candidate(
        cid=f"ocr{i}",
        index=i,
        label=item.label,
        source="ocr",
        role="VisibleText",
        local_rect=r,
        global_rect=Rect(bounds.x + r.x, bounds.y + r.y, r.w, r.h),
        norm_x=max(0, min(1000, round(r.cx / max(1.0, bounds.w) * 1000))),
        norm_y=max(0, min(1000, round(r.cy / max(1.0, bounds.h) * 1000))),
    )


class IncrementalOCR:
    """One instance per window session. Reset on stream gaps and generation changes."""

    def __init__(self, extractor: Callable[[CapturedFrame], list[Candidate]] = extract_ocr_candidates):
        self._extract = extractor
        self.reset()

    def reset(self) -> None:
        self._key: tuple | None = None
        self._pixels: Image.Image | None = None
        self._text: tuple[_Text, ...] = ()

    def extract(self, frame: CapturedFrame, *, force: bool = False) -> list[Candidate]:
        # Match Vision's RGB conversion; RGBA getbbox otherwise checks only alpha.
        pixels = frame.image.convert("RGB")
        key = (frame.window, frame.bounds, pixels.size, frame.scale_x, frame.scale_y)
        result = None
        if not force and key == self._key and self._pixels is not None:
            diff = ImageChops.difference(self._pixels, pixels).getbbox()
            if diff is None:
                result = self._text
            elif len(self._text) < _MAX_ITEMS:
                result = self._update_band(frame, diff[1], diff[3])
        if result is None:
            result = tuple(_Text(c.label, c.local_rect) for c in self._extract(frame))
        # A failed Vision request and a genuinely blank image both return [].
        if result:
            self._key, self._pixels, self._text = key, pixels, result
        else:
            self.reset()
        return [_candidate(t, i, frame.bounds) for i, t in enumerate(result)]

    def _update_band(self, frame: CapturedFrame, top: int, bottom: int) -> tuple[_Text, ...] | None:
        # Full-width strips avoid cutting long horizontal CJK/Latin lines.
        w, h = frame.image.size
        top = max(0, (top // _BAND - 1) * _BAND)
        bottom = min(h, ((bottom - 1) // _BAND + 2) * _BAND)
        if (bottom - top) * 2 >= h:
            return None

        bounds = frame.bounds
        y0, y1 = top * bounds.h / h, bottom * bounds.h / h
        before, after = [], []
        for item in self._text:
            r = item.box
            if r.bottom <= y0:
                before.append(item)
            elif r.y >= y1:
                after.append(item)
            elif r.y < y0 or (bottom < h and r.bottom > y1):
                return None  # an existing line straddles a crop boundary

        crop = replace(
            frame,
            image=frame.image.crop((0, top, w, bottom)),
            bounds=Rect(bounds.x, bounds.y + y0, bounds.w, y1 - y0),
        )
        lines = self._extract(crop)
        if not lines or len(before) + len(lines) + len(after) >= _MAX_ITEMS:
            return None

        updated = []
        for c in lines:
            box = c.local_rect
            if (top and box.y <= 2) or (bottom < h and box.bottom >= crop.bounds.h - 2):
                return None  # a newly detected line may have been clipped
            updated.append(_Text(c.label, replace(box, y=box.y + y0)))
        return (*before, *updated, *after)
