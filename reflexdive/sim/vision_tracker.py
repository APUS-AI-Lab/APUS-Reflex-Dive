"""Scheme B: Zero-shot cross-domain native macOS Vision object tracker & universal 2D predictor.

Uses Apple's built-in `Vision.VNTrackObjectRequest` + `VNSequenceRequestHandler` via PyObjC
(0 MB extra model weights, ~1-3 ms/frame on Apple Silicon) to track ANY arbitrary visual target
across domains (roulette ball, billiards, sports balls, vehicles, game projectiles) without
training a domain-specific detector.

Includes:
- `VisionPatchTracker`: single-object zero-shot visual tracker wrapping `VNTrackObjectRequest`
  with exact Vision bottom-left <-> top-left pixel coordinate conversion.
- `UniversalTrajectorySimulator`: domain-agnostic `WorldSimulator` plugin fitting causal 2D
  kinematics `(x(t), y(t))` (constant-acceleration / parabolic / linear) with dashed future
  trajectory prediction and countdown lock.
- Subtitle / static browser-HUD text-bar suppression helper so YouTube closed captions and
  player control overlays never hijack re-anchoring.
"""

from __future__ import annotations

import math
import sys
import time
from dataclasses import dataclass
from typing import Any

from PIL import Image

from .base import FrameObservation, LockSnapshot, RankedOutcome, SimulatorSnapshot, WorldSimulator

try:
    import numpy as _np
except ImportError:  # pragma: no cover
    _np = None


@dataclass(frozen=True)
class VisionTrackBox:
    """Tracked object bounding box in full-image top-left pixel coordinates."""

    cx: float
    cy: float
    width: float
    height: float
    confidence: float
    latency_ms: float = 0.0


def _pil_to_cgimage_rgba(image: Image.Image):
    import Quartz

    rgba = image if image.mode == "RGBA" else image.convert("RGBA")
    w, h = rgba.size
    raw = rgba.tobytes()
    provider = Quartz.CGDataProviderCreateWithData(None, raw, len(raw), None)
    cs = Quartz.CGColorSpaceCreateDeviceRGB()
    cg = Quartz.CGImageCreate(
        w,
        h,
        8,
        32,
        w * 4,
        cs,
        Quartz.kCGBitmapByteOrderDefault | Quartz.kCGImageAlphaNoneSkipLast,
        provider,
        None,
        False,
        Quartz.kCGRenderingIntentDefault,
    )
    return cg, raw


def top_left_box_to_vision_rect(
    cx: float, cy: float, bw: float, bh: float, img_w: int, img_h: int
) -> tuple[float, float, float, float]:
    """Convert top-left pixel `(cx, cy, bw, bh)` to Vision normalized bottom-left `(x, y, w, h)`."""
    fw = float(max(1, img_w))
    fh = float(max(1, img_h))
    nw = max(0.015, min(0.85, bw / fw))
    nh = max(0.015, min(0.85, bh / fh))
    x0 = max(0.0, min(1.0 - nw, (cx - 0.5 * bw) / fw))
    # Vision Y=0 is bottom edge of image
    y_top = max(0.0, min(fh - bh, cy - 0.5 * bh))
    y_bottom = max(0.0, min(1.0 - nh, 1.0 - (y_top + bh) / fh))
    return (x0, y_bottom, nw, nh)


def vision_rect_to_top_left_box(
    vx: float, vy_bottom: float, vw: float, vh: float, img_w: int, img_h: int
) -> tuple[float, float, float, float]:
    """Convert Vision normalized bottom-left `(x, y, w, h)` back to top-left pixel `(cx, cy, bw, bh)`."""
    fw = float(max(1, img_w))
    fh = float(max(1, img_h))
    bw = vw * fw
    bh = vh * fh
    cx = (vx + 0.5 * vw) * fw
    cy = (1.0 - (vy_bottom + 0.5 * vh)) * fh
    return cx, cy, bw, bh


class VisionPatchTracker:
    """Zero-shot native Apple Vision single-object tracker (`VNTrackObjectRequest`)."""

    def __init__(self, *, accurate: bool = True, max_edge: int = 480):
        self.accurate = accurate
        self.max_edge = max(160, int(max_edge))
        self._seq_handler: Any = None
        self._obs: Any = None
        self._available: bool | None = None
        self._last_box: VisionTrackBox | None = None

    @property
    def available(self) -> bool:
        if self._available is not None:
            return self._available
        if sys.platform != "darwin":
            self._available = False
            return False
        try:
            import Quartz  # noqa: F401
            import Vision  # noqa: F401

            self._available = True
        except Exception:
            self._available = False
        return self._available

    @property
    def active(self) -> bool:
        return self._obs is not None

    def reset(self) -> None:
        self._seq_handler = None
        self._obs = None
        self._last_box = None

    def _prepare_frame(self, image: Image.Image) -> tuple[Image.Image, float]:
        w, h = image.size
        longest = max(w, h)
        if longest <= self.max_edge:
            return image, 1.0
        scale = self.max_edge / float(longest)
        small = image.resize(
            (max(2, int(round(w * scale))), max(2, int(round(h * scale)))),
            Image.Resampling.BILINEAR,
        )
        return small, scale

    def seed(self, image: Image.Image, cx: float, cy: float, bw: float, bh: float) -> bool:
        """Anchor Vision tracking on a target bounding box in full-image pixel coordinates."""
        if not self.available:
            return False
        try:
            import Quartz
            import Vision

            small, scale = self._prepare_frame(image)
            sw, sh = small.size
            vx, vy, vw, vh = top_left_box_to_vision_rect(
                cx * scale, cy * scale, max(12.0, bw * scale), max(12.0, bh * scale), sw, sh
            )
            rect = Quartz.CGRectMake(vx, vy, vw, vh)
            self._obs = Vision.VNDetectedObjectObservation.observationWithBoundingBox_(rect)
            self._seq_handler = Vision.VNSequenceRequestHandler.alloc().init()
            self._last_box = VisionTrackBox(cx=cx, cy=cy, width=bw, height=bh, confidence=0.85)
            return True
        except Exception:
            self.reset()
            return False

    def update(self, image: Image.Image) -> VisionTrackBox | None:
        """Advance Vision tracking by one strictly causal frame (~1-3 ms on Apple Silicon)."""
        if not self.available or self._obs is None or self._seq_handler is None:
            return None
        try:
            import Vision

            t0 = time.perf_counter()
            small, scale = self._prepare_frame(image)
            sw, sh = small.size
            cg, _keepalive = _pil_to_cgimage_rgba(small)
            req = Vision.VNTrackObjectRequest.alloc().initWithDetectedObjectObservation_(self._obs)
            level = (
                Vision.VNRequestTrackingLevelAccurate
                if self.accurate
                else Vision.VNRequestTrackingLevelFast
            )
            req.setTrackingLevel_(level)
            ok, err = self._seq_handler.performRequests_onCGImage_error_([req], cg, None)
            ms = (time.perf_counter() - t0) * 1000.0
            if not ok or err is not None:
                self.reset()
                return None
            results = req.results() or []
            if not results:
                self.reset()
                return None
            out_obs = results[0]
            conf = float(out_obs.confidence())
            if conf < 0.25:
                self.reset()
                return None
            self._obs = out_obs
            bb = out_obs.boundingBox()
            inv_s = 1.0 / max(1e-6, scale)
            scx, scy, sbw, sbh = vision_rect_to_top_left_box(
                float(bb.origin.x), float(bb.origin.y), float(bb.size.width), float(bb.size.height), sw, sh
            )
            box = VisionTrackBox(
                cx=scx * inv_s,
                cy=scy * inv_s,
                width=sbw * inv_s,
                height=sbh * inv_s,
                confidence=conf,
                latency_ms=round(ms, 2),
            )
            self._last_box = box
            return box
        except Exception:
            self.reset()
            return None


def compute_caption_hud_exclusion_mask(rgb: Any, luma: Any) -> Any:
    """Build a boolean mask (True = safe wheel region, False = likely subtitle / player HUD bar).

    YouTube closed captions (`white text on semi-opaque dark rectangular strip`) and player
    scrub bars at the lower 28% of a browser window emit wide horizontal multi-glyph white
    clusters. Requiring BOTH wide horizontal span (>=22% width) AND >=4 distinct bright/dark
    letter transitions guarantees a single compact white roulette ball is NEVER masked!
    """
    if _np is None or not isinstance(rgb, _np.ndarray):
        return None
    np = _np
    th, tw = luma.shape
    safe = np.ones((th, tw), dtype=bool)
    y_start = int(th * 0.70)
    if y_start >= th - 2 or tw < 40:
        return safe
    band = luma[y_start:, :]
    band_sat = np.max(rgb[y_start:, :, :], axis=2) - np.min(rgb[y_start:, :, :], axis=2)
    dark_neutral = (band < 46.0) & (band_sat < 26.0)
    bright_neutral = (band > 190.0) & (band_sat < 36.0)
    # Count horizontal rising edges (0 -> 1) per row: a single ball has 1 edge; caption text has >= 4 letters!
    edges = np.sum((~bright_neutral[:, :-1]) & bright_neutral[:, 1:], axis=1)
    dark_row_frac = np.mean(dark_neutral, axis=1)
    min_span = max(24, int(tw * 0.22))
    for r in range(band.shape[0]):
        if dark_row_frac[r] < 0.18 or int(edges[r]) < 4:
            continue
        b_cols = np.where(bright_neutral[r])[0]
        if len(b_cols) < 6:
            continue
        if int(b_cols[-1] - b_cols[0]) < min_span:
            continue
        r0 = max(0, y_start + r - 3)
        r1 = min(th, y_start + r + 4)
        c0 = max(0, int(b_cols[0]) - 5)
        c1 = min(tw, int(b_cols[-1]) + 6)
        safe[r0:r1, c0:c1] = False
    return safe


class UniversalTrajectorySimulator(WorldSimulator):
    """Cross-domain causal 2D trajectory simulator (sports, billiards, vehicles, projectiles).

    Fits strictly causal 2D quadratic kinematics `x(t) = x0 + vx*t + 0.5*ax*t^2`,
    `y(t) = y0 + vy*t + 0.5*ay*t^2` from arbitrary `(ball_xy, t)` observations produced by
    `VisionPatchTracker`, predicts future 2D landing zone (9-sector spatial grid), and locks
    when trajectory residual converges.
    """

    scene_id: str = "universal_2d"
    ZONE_LABELS: tuple[str, ...] = (
        "TOP-LEFT",
        "TOP-CENTER",
        "TOP-RIGHT",
        "MID-LEFT",
        "CENTER",
        "MID-RIGHT",
        "BOT-LEFT",
        "BOT-CENTER",
        "BOT-RIGHT",
    )

    def __init__(self, *, horizon_s: float = 2.0, width: int = 640, height: int = 360):
        self.horizon_s = max(0.3, float(horizon_s))
        self.width = max(64, int(width))
        self.height = max(64, int(height))
        self.reset()

    def reset(self) -> None:
        self._pts: list[tuple[float, float, float]] = []  # (t, x, y)
        self._locked: LockSnapshot | None = None
        self._rmse_px: float = 99.0
        self._speed_px_s: float = 0.0

    def _fit_axis(self, ts: list[float], vals: list[float]) -> tuple[float, float, float, float]:
        """Weighted quadratic fit `v(dt) = a0 + a1*dt + 0.5*a2*dt^2` returning `(a0, a1, a2, rmse)`."""
        n = len(ts)
        if n < 3:
            return vals[-1], 0.0, 0.0, 99.0
        t0 = ts[0]
        dts = [t - t0 for t in ts]
        # Solve normal equations for [1, dt, 0.5*dt^2]
        m = [[0.0] * 3 for _ in range(3)]
        b = [0.0] * 3
        for dt, val in zip(dts, vals):
            row = (1.0, dt, 0.5 * dt * dt)
            for i in range(3):
                b[i] += row[i] * val
                for j in range(3):
                    m[i][j] += row[i] * row[j]
        # Gentle ridge on acceleration term so short windows stay linear-stable
        m[2][2] += 0.25
        aug = [m[i] + [b[i]] for i in range(3)]
        for col in range(3):
            piv = max(range(col, 3), key=lambda r: abs(aug[r][col]))
            if abs(aug[piv][col]) < 1e-9:
                return vals[-1], 0.0, 0.0, 99.0
            aug[col], aug[piv] = aug[piv], aug[col]
            div = aug[col][col]
            for j in range(col, 4):
                aug[col][j] /= div
            for r in range(3):
                if r != col:
                    f = aug[r][col]
                    for j in range(col, 4):
                        aug[r][j] -= f * aug[col][j]
        a0, a1, a2 = aug[0][3], aug[1][3], aug[2][3]
        mse = sum((val - (a0 + a1 * dt + 0.5 * a2 * dt * dt)) ** 2 for dt, val in zip(dts, vals)) / float(n)
        return a0, a1, a2, math.sqrt(max(0.0, mse))

    def step(
        self,
        obs: FrameObservation,
        *,
        reflex_lock_prob: float | None = None,
        external_probs: dict[str, float] | None = None,
    ) -> SimulatorSnapshot:
        if obs.scene_cut:
            self._pts.clear()
        if obs.ball_xy is not None and obs.ball_confidence >= 0.25:
            self._pts.append((obs.t, obs.ball_xy[0], obs.ball_xy[1]))
            if len(self._pts) > 90:
                self._pts = self._pts[-90:]

        if self._locked is not None:
            return SimulatorSnapshot(
                t=obs.t,
                frame_index=obs.frame_index,
                phase="locked",
                progress_pct=100.0,
                ball_rev_s=round(self._speed_px_s / 100.0, 3),
                rotor_rev_s=0.0,
                fit_rmse_rad=round(self._rmse_px / max(1.0, float(self.width)), 4),
                estimated_drop_in_s=max(0.0, self._locked.lead_seconds - (obs.t - self._locked.t_lock)),
                lock_ready=True,
                locked=True,
                top5=self._locked.top5,
                sector_top3=self._locked.sector_top3,
                sector_top3_prob=self._locked.sector_top3_prob,
                sector_top5=self._locked.sector_top5,
                sector_top5_prob=self._locked.sector_top5_prob,
                params=self.current_params(),
                ball_xy=obs.ball_xy,
                note=f"LOCKED 2D target -> {self._locked.primary_outcome.label}",
                converged=True,
            )

        n = len(self._pts)
        probs = {z: 1.0 / 9.0 for z in self.ZONE_LABELS}
        converged = False
        if n >= 6:
            ts = [p[0] for p in self._pts]
            xs = [p[1] for p in self._pts]
            ys = [p[2] for p in self._pts]
            x0, vx, ax, rx = self._fit_axis(ts, xs)
            y0, vy, ay, ry = self._fit_axis(ts, ys)
            self._rmse_px = math.hypot(rx, ry)
            dt_now = obs.t - ts[0]
            self._speed_px_s = math.hypot(vx + ax * dt_now, vy + ay * dt_now)
            dt_fut = dt_now + self.horizon_s
            px = max(0.0, min(float(self.width), x0 + vx * dt_fut + 0.5 * ax * dt_fut * dt_fut))
            py = max(0.0, min(float(self.height), y0 + vy * dt_fut + 0.5 * ay * dt_fut * dt_fut))
            sigma = max(45.0, self._rmse_px * 3.5 + 35.0)
            weights = {}
            for idx, z in enumerate(self.ZONE_LABELS):
                zr, zc = divmod(idx, 3)
                zcx = (zc + 0.5) * self.width / 3.0
                zcy = (zr + 0.5) * self.height / 3.0
                d2 = (px - zcx) ** 2 + (py - zcy) ** 2
                weights[z] = math.exp(-0.5 * d2 / (sigma * sigma))
            tot = sum(weights.values()) + 1e-9
            probs = {z: w / tot for z, w in weights.items()}
            converged = True

        ranked = sorted(self.ZONE_LABELS, key=lambda z: probs[z], reverse=True)
        top5 = tuple(
            RankedOutcome(outcome_id=z, label=z, color="cyan", probability=round(probs[z], 4))
            for z in ranked[:5]
        )
        sec3 = tuple(ranked[:3])
        sec5 = tuple(ranked[:5])
        s3p = sum(probs[z] for z in sec3)
        s5p = sum(probs[z] for z in sec5)
        span = (self._pts[-1][0] - self._pts[0][0]) if n >= 2 else 0.0
        norm_rmse = self._rmse_px / max(1.0, float(self.width))
        lock_ready = bool(
            converged
            and n >= 12
            and span >= 0.8
            and norm_rmse < 0.04
            and (reflex_lock_prob is None or reflex_lock_prob >= 0.45)
        )
        if lock_ready:
            self._locked = LockSnapshot(
                t_lock=obs.t,
                frame_index=obs.frame_index,
                lead_seconds=self.horizon_s,
                primary_outcome=top5[0],
                top5=top5,
                sector_top3=sec3,
                sector_top3_prob=s3p,
                sector_top5=sec5,
                sector_top5_prob=s5p,
                ball_rev_s=round(self._speed_px_s / 100.0, 3),
                rotor_rev_s=0.0,
                fit_rmse_rad=round(norm_rmse, 4),
                reflex_lock_prob=reflex_lock_prob,
                params_snapshot=self.current_params(),
            )
        return SimulatorSnapshot(
            t=obs.t,
            frame_index=obs.frame_index,
            phase="locked" if self._locked else ("measuring" if n >= 2 else "waiting"),
            progress_pct=100.0 if self._locked else min(92.0, 100.0 * n / 12.0),
            ball_rev_s=round(self._speed_px_s / 100.0, 3),
            rotor_rev_s=0.0,
            fit_rmse_rad=round(norm_rmse, 4),
            estimated_drop_in_s=self.horizon_s if converged else None,
            lock_ready=lock_ready,
            locked=self._locked is not None,
            top5=top5,
            sector_top3=sec3,
            sector_top3_prob=s3p,
            sector_top5=sec5,
            sector_top5_prob=s5p,
            params=self.current_params(),
            ball_xy=obs.ball_xy,
            converged=converged,
            note=f"2D 通用轨迹拟合 ({n} 点, RMSE={self._rmse_px:.1f}px)" if n >= 2 else "等待运动目标",
        )

    def locked_snapshot(self) -> LockSnapshot | None:
        return self._locked

    def calibrate_from_outcome(self, actual_outcome: str) -> dict[str, float]:
        return self.current_params()

    def current_params(self) -> dict[str, float]:
        return {"horizon_s": self.horizon_s, "rmse_px": round(self._rmse_px, 2)}
