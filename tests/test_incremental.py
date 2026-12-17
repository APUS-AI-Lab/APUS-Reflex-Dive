from dataclasses import replace

import pytest
from PIL import Image

from reflexdive.engine.incremental import IncrementalOCR
from reflexdive.mac.ocr import merge_candidates
from reflexdive.types import Candidate, CapturedFrame, Rect, WindowInfo


def frame():
    bounds = Rect(50, -100, 160, 240)
    window = WindowInfo(1, 2, "app", "test", "title", bounds)
    return CapturedFrame(Image.new("RGBA", (320, 480), (255, 0, 0, 255)), bounds, window, 2, 2)


def text(y, label="原文"):
    r = Rect(20, y, 30, 10)
    return Candidate("old", 7, label, "VisibleText", "ocr", r, r, 0, 0)


def test_static_ocr_is_isolated_from_merger_and_color_only_delta_remaps_retina():
    f = frame()
    calls = []

    def recognize(part):
        calls.append(part.bounds)
        if part.bounds == f.bounds:
            return [text(10), text(120), text(200)]
        return [text(120 + f.bounds.y - part.bounds.y, "更新")]

    ocr = IncrementalOCR(recognize)
    old = ocr.extract(f)
    merge_candidates([], old)
    old[1].label = "mutated"
    fresh = ocr.extract(f)
    assert fresh[1].label == "原文" and fresh[1].cid == "ocr1"
    assert len(calls) == 1
    f.image.putpixel((50, 240), (0, 130, 0, 255))  # same grayscale intensity
    updated = ocr.extract(f)
    assert calls == [f.bounds, Rect(50, -4, 160, 48)]
    assert [c.label for c in updated] == ["原文", "更新", "原文"]
    assert updated[1].global_rect == Rect(70, 20, 30, 10)
    assert (updated[1].norm_x, updated[1].norm_y) == (219, 521)
    assert updated == ocr.extract(f)
    assert len(calls) == 2


@pytest.mark.parametrize("case", ["new_edge", "old_edge", "missing", "wide", "cap"])
def test_uncertain_band_uses_full_frame(case):
    f = frame()
    calls = []

    def recognize(part):
        calls.append(part.bounds)
        if len(calls) == 1:
            return [text(95 if case == "old_edge" else 120)] * (120 if case == "cap" else 1)
        if part.bounds != f.bounds:
            return [] if case == "missing" else [text(0)]
        return [text(160, "full")]

    ocr = IncrementalOCR(recognize)
    ocr.extract(f)
    f.image.putpixel((40, 240), (0, 0, 0, 255))
    if case == "wide":
        f.image.putpixel((40, 10), (0, 0, 0, 255))
    assert ocr.extract(f)[0].label == "full"
    assert calls[-1] == f.bounds


def test_window_geometry_reset_force_and_blank_failure():
    f = frame()
    calls = []

    def recognize(part):
        calls.append(part)
        return [] if len(calls) == 1 else [text(0)]

    ocr = IncrementalOCR(recognize)
    assert not ocr.extract(f)
    assert ocr.extract(f)
    ocr.extract(f, force=True)
    ocr.reset()
    ocr.extract(f)
    ocr.extract(replace(f, window=replace(f.window, pid=123)))
    ocr.extract(replace(f, bounds=replace(f.bounds, x=99)))
    assert len(calls) == 6
