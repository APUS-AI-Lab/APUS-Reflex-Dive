"""Zero-dependency native macOS CoreML + Vision detector for roulette `ball` and `zero_pocket`.

Runs a ~6 MB FP16 YOLOv8-nano CoreML model (exported with fused NMS) directly on Apple Neural
Engine / GPU via PyObjC `CoreML` + `Vision` + `Quartz` — zero PyTorch, Ultralytics, or OpenCV
runtime dependencies inside the packaged `.app`.

Features:
- Lazy-loaded singleton/instance cache: 0 MB RAM overhead when unused.
- Aspect-preserving square letterbox ROI crop around the calibrated wheel so even small wheels
  inside a 1080p YouTube browser window keep full 512x512 pixel resolution on the ball.
- Exact Vision bottom-left -> top-left full-frame coordinate inverse projection.
- Graceful unavailable handling when running on non-macOS or before a model file is installed.
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from PIL import Image

DEFAULT_MODEL_FILENAME = "roulette_yolov8n.mlpackage"
DEFAULT_COMPILED_FILENAME = "roulette_yolov8n.mlmodelc"
USER_MODEL_DIR = Path.home() / ".reflexdive" / "models"
BUNDLED_MODEL_DIR = Path(__file__).resolve().parent / "models"

BALL_LABELS: frozenset[str] = frozenset({"ball", "roulette_ball", "roulette-ball", "0"})
ZERO_LABELS: frozenset[str] = frozenset({"zero_pocket", "zero", "green_zero", "green-zero", "0_pocket", "1"})


@dataclass(frozen=True)
class DetectedBox:
    """Single detected object in full-frame top-left pixel coordinates."""

    label: str  # canonical: "ball" | "zero_pocket"
    confidence: float
    cx: float
    cy: float
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def width(self) -> float:
        return max(0.0, self.x2 - self.x1)

    @property
    def height(self) -> float:
        return max(0.0, self.y2 - self.y1)


@dataclass(frozen=True)
class FrameDetections:
    """Per-frame detection outputs from a `RouletteObjectDetector`."""

    balls: tuple[DetectedBox, ...] = ()
    zeros: tuple[DetectedBox, ...] = ()
    inference_ms: float = 0.0
    backend: str = "coreml_ane"


class RouletteObjectDetector(Protocol):
    """Protocol implemented by CoreML (and mock test) 2-class roulette object detectors."""

    @property
    def available(self) -> bool: ...

    def detect(
        self,
        image: Image.Image,
        *,
        roi_box: tuple[float, float, float, float] | None = None,
        conf_threshold: float = 0.15,
    ) -> FrameDetections: ...


def resolve_coreml_model_path(explicit_path: str | Path | None = None) -> Path | None:
    """Locate the CoreML roulette model checking explicit path, env var, user dir, and bundle."""
    candidates: list[Path] = []
    if explicit_path:
        candidates.append(Path(explicit_path).expanduser())
    env_p = os.environ.get("REFLEXDIVE_ROULETTE_COREML_MODEL", "").strip()
    if env_p:
        candidates.append(Path(env_p).expanduser())
    candidates.extend(
        [
            USER_MODEL_DIR / DEFAULT_COMPILED_FILENAME,
            USER_MODEL_DIR / DEFAULT_MODEL_FILENAME,
            BUNDLED_MODEL_DIR / DEFAULT_COMPILED_FILENAME,
            BUNDLED_MODEL_DIR / DEFAULT_MODEL_FILENAME,
        ]
    )
    for cand in candidates:
        if cand.exists():
            return cand
    return None


def prepare_square_letterbox_crop(
    image: Image.Image,
    roi_box: tuple[float, float, float, float] | None,
    target_size: int = 512,
    pad_color: tuple[int, int, int] = (114, 114, 114),
) -> tuple[Image.Image, float, float, float, float, float]:
    """Crop optional ROI and letterbox into a square RGB image without aspect distortion.

    Returns `(square_img, roi_x0, roi_y0, scale, pad_x, pad_y)` where a normalized point
    `(nx, ny)` in `[0, 1]` top-left on `square_img` maps back to full-frame pixel coordinates:
        `full_x = roi_x0 + (nx * target_size - pad_x) / scale`
        `full_y = roi_y0 + (ny * target_size - pad_y) / scale`
    """
    w, h = image.size
    if roi_box is not None:
        x0 = max(0, int(round(roi_box[0])))
        y0 = max(0, int(round(roi_box[1])))
        x1 = min(w, max(x0 + 8, int(round(roi_box[2]))))
        y1 = min(h, max(y0 + 8, int(round(roi_box[3]))))
        crop = image.crop((x0, y0, x1, y1)).convert("RGB")
    else:
        x0, y0 = 0, 0
        crop = image.convert("RGB")

    cw, ch = crop.size
    scale = float(target_size) / float(max(1, max(cw, ch)))
    rw = max(1, int(round(cw * scale)))
    rh = max(1, int(round(ch * scale)))
    resized = crop.resize((rw, rh), Image.Resampling.BILINEAR)
    pad_x = (target_size - rw) // 2
    pad_y = (target_size - rh) // 2
    canvas = Image.new("RGB", (target_size, target_size), pad_color)
    canvas.paste(resized, (pad_x, pad_y))
    return canvas, float(x0), float(y0), scale, float(pad_x), float(pad_y)


def vision_bbox_to_full_frame(
    vx: float,
    vy_bottom: float,
    vw: float,
    vh: float,
    *,
    target_size: int,
    roi_x0: float,
    roi_y0: float,
    scale: float,
    pad_x: float,
    pad_y: float,
    full_w: int,
    full_h: int,
) -> tuple[float, float, float, float, float, float]:
    """Convert Vision normalized bottom-left bbox `(vx, vy_bottom, vw, vh)` to full-frame top-left pixels."""
    sx1 = vx * target_size
    sx2 = (vx + vw) * target_size
    # Vision origin is bottom-left; invert Y to top-left square coordinates
    sy1 = (1.0 - (vy_bottom + vh)) * target_size
    sy2 = (1.0 - vy_bottom) * target_size

    inv_s = 1.0 / max(1e-6, scale)
    x1 = max(0.0, min(float(full_w), roi_x0 + (sx1 - pad_x) * inv_s))
    y1 = max(0.0, min(float(full_h), roi_y0 + (sy1 - pad_y) * inv_s))
    x2 = max(0.0, min(float(full_w), roi_x0 + (sx2 - pad_x) * inv_s))
    y2 = max(0.0, min(float(full_h), roi_y0 + (sy2 - pad_y) * inv_s))
    cx = 0.5 * (x1 + x2)
    cy = 0.5 * (y1 + y2)
    return cx, cy, x1, y1, x2, y2


def _canonical_label(raw_label: str) -> str | None:
    low = raw_label.strip().lower()
    if low in BALL_LABELS or "ball" in low:
        return "ball"
    if low in ZERO_LABELS or "zero" in low:
        return "zero_pocket"
    return None


def _pil_rgb_to_cgimage(img: Image.Image):
    """Create a Quartz CGImage directly from an RGB PIL Image without PNG/JPEG encoding."""
    import Quartz

    rgb = img if img.mode == "RGB" else img.convert("RGB")
    w, h = rgb.size
    rgba = rgb.convert("RGBA")
    raw = rgba.tobytes()
    provider = Quartz.CGDataProviderCreateWithData(None, raw, len(raw), None)
    cs = Quartz.CGColorSpaceCreateDeviceRGB()
    bitmap_info = Quartz.kCGBitmapByteOrderDefault | Quartz.kCGImageAlphaNoneSkipLast
    cg_img = Quartz.CGImageCreate(
        w,
        h,
        8,
        32,
        w * 4,
        cs,
        bitmap_info,
        provider,
        None,
        False,
        Quartz.kCGRenderingIntentDefault,
    )
    # Keep `raw` reference alive by returning alongside `cg_img` until Vision finishes reading
    return cg_img, raw


class CoreMLRouletteDetector:
    """Native macOS CoreML + Vision 2-class (`ball`, `zero_pocket`) detector."""

    def __init__(
        self,
        model_path: str | Path | None = None,
        *,
        input_size: int = 512,
    ):
        self.model_path = resolve_coreml_model_path(model_path)
        self.input_size = max(256, int(input_size))
        self._lock = threading.Lock()
        self._vn_model = None
        self._load_error: str | None = None
        self._loaded = False

    @property
    def available(self) -> bool:
        if self.model_path is None or not self.model_path.exists():
            return False
        if self._loaded:
            return self._vn_model is not None
        try:
            self._ensure_loaded()
            return self._vn_model is not None
        except Exception:
            return False

    @property
    def load_error(self) -> str | None:
        return self._load_error

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            self._loaded = True
            if self.model_path is None or not self.model_path.exists():
                self._load_error = "CoreML roulette model file not found"
                return
            try:
                import CoreML
                import Vision
                from Foundation import NSURL

                url = NSURL.fileURLWithPath_(str(self.model_path))
                compiled_url = url
                if self.model_path.suffix != ".mlmodelc":
                    compiled_url, err = CoreML.MLModel.compileModelAtURL_error_(url, None)
                    if err is not None or compiled_url is None:
                        self._load_error = f"CoreML compile failed: {err}"
                        return
                cfg = CoreML.MLModelConfiguration.alloc().init()
                cfg.setComputeUnits_(CoreML.MLComputeUnitsAll)
                ml_model, err = CoreML.MLModel.modelWithContentsOfURL_configuration_error_(
                    compiled_url, cfg, None
                )
                if err is not None or ml_model is None:
                    self._load_error = f"MLModel load failed: {err}"
                    return
                vn_model, err = Vision.VNCoreMLModel.modelForMLModel_error_(ml_model, None)
                if err is not None or vn_model is None:
                    self._load_error = f"VNCoreMLModel init failed: {err}"
                    return
                self._vn_model = vn_model
            except Exception as exc:
                self._load_error = f"{type(exc).__name__}: {exc}"
                self._vn_model = None

    def detect(
        self,
        image: Image.Image,
        *,
        roi_box: tuple[float, float, float, float] | None = None,
        conf_threshold: float = 0.15,
    ) -> FrameDetections:
        self._ensure_loaded()
        if self._vn_model is None:
            return FrameDetections(backend="unavailable")

        import Vision

        t0 = time.perf_counter()
        full_w, full_h = image.size
        sq_img, roi_x0, roi_y0, scale, pad_x, pad_y = prepare_square_letterbox_crop(
            image, roi_box, target_size=self.input_size
        )
        cg_img, _raw_keepalive = _pil_rgb_to_cgimage(sq_img)

        req = Vision.VNCoreMLRequest.alloc().initWithModel_(self._vn_model)
        req.setImageCropAndScaleOption_(Vision.VNImageCropAndScaleOptionScaleFill)
        handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cg_img, {})
        ok, err = handler.performRequests_error_([req], None)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if not ok or err is not None:
            return FrameDetections(inference_ms=elapsed_ms, backend="coreml_error")

        balls: list[DetectedBox] = []
        zeros: list[DetectedBox] = []
        results = req.results() or []
        for obs in results:
            labels = obs.labels() if hasattr(obs, "labels") else None
            if not labels:
                continue
            top = labels[0]
            conf = float(top.confidence())
            if conf < conf_threshold:
                continue
            canon = _canonical_label(str(top.identifier()))
            if canon is None:
                continue
            bb = obs.boundingBox()
            cx, cy, x1, y1, x2, y2 = vision_bbox_to_full_frame(
                float(bb.origin.x),
                float(bb.origin.y),
                float(bb.size.width),
                float(bb.size.height),
                target_size=self.input_size,
                roi_x0=roi_x0,
                roi_y0=roi_y0,
                scale=scale,
                pad_x=pad_x,
                pad_y=pad_y,
                full_w=full_w,
                full_h=full_h,
            )
            box = DetectedBox(label=canon, confidence=conf, cx=cx, cy=cy, x1=x1, y1=y1, x2=x2, y2=y2)
            if canon == "ball":
                balls.append(box)
            else:
                zeros.append(box)

        balls.sort(key=lambda b: b.confidence, reverse=True)
        zeros.sort(key=lambda b: b.confidence, reverse=True)
        return FrameDetections(
            balls=tuple(balls),
            zeros=tuple(zeros),
            inference_ms=round(elapsed_ms, 2),
            backend="coreml_ane",
        )


_GLOBAL_DETECTOR_LOCK = threading.Lock()
_GLOBAL_DETECTOR_CACHE: dict[tuple[str | None, int], CoreMLRouletteDetector] = {}


def get_shared_coreml_detector(
    model_path: str | Path | None = None,
    *,
    input_size: int = 512,
) -> CoreMLRouletteDetector | None:
    """Return a lazily cached `CoreMLRouletteDetector` if a CoreML model is present and usable."""
    resolved = resolve_coreml_model_path(model_path)
    if resolved is None:
        return None
    key = (str(resolved), int(input_size))
    with _GLOBAL_DETECTOR_LOCK:
        det = _GLOBAL_DETECTOR_CACHE.get(key)
        if det is None:
            det = CoreMLRouletteDetector(resolved, input_size=input_size)
            _GLOBAL_DETECTOR_CACHE[key] = det
    return det if det.available else None
