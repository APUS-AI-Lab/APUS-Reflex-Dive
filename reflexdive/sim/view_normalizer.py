"""View-invariant dual-ellipse perspective normalization and causal ball/rotor tracking.

Decouples arbitrary camera perspective (90° overhead, 45° oblique, 30° side view, off-center
crops, and mid-spin camera cuts) from the downstream physics simulator by projecting every frame
into canonical top-down polar coordinates `(theta, r_norm)`.

First-principles two-stage auto-calibration:
1. Persistent dense temporal motion isolates the spinning `inner_rotor` (rejecting
   static backgrounds, static YouTube chrome/HUDs, and single-frame transient motion). A 36-sector
   outer rim contour + least-squares ellipse fit recovers `inner_rotor` to sub-2px accuracy.
2. Bright moving pixels strictly outside `inner_rotor` isolate the rolling ball arc on the
   elevated `outer_track`, fitting `outer_track` independently to cancel vertical parallax!
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from PIL import Image

from .base import FrameObservation
from .coreml_detector import DetectedBox, FrameDetections, RouletteObjectDetector
from .video_io import AudioFrameFeatures
from .vision_tracker import VisionPatchTracker, compute_caption_hud_exclusion_mask

try:
    import numpy as _np
except ImportError:  # pragma: no cover - pure-Python fallback when voice/numpy extras absent
    _np = None

TWO_PI = 2.0 * math.pi


def wrap_angle(rad: float) -> float:
    return rad % TWO_PI


def angle_diff(a: float, b: float) -> float:
    """Shortest signed angular difference `a - b` in `(-pi, pi]`."""
    return (a - b + math.pi) % TWO_PI - math.pi


@dataclass(frozen=True)
class EllipseModel:
    """2D ellipse representing a circular ring viewed under perspective tilt."""

    cx: float
    cy: float
    rx: float
    ry: float
    rot_rad: float = 0.0

    def image_to_polar(self, x: float, y: float) -> tuple[float, float]:
        """Project image pixel `(x, y)` onto canonical top-down `(theta, r_norm)`."""
        dx = x - self.cx
        dy = y - self.cy
        c = math.cos(self.rot_rad)
        s = math.sin(self.rot_rad)
        u = (dx * c + dy * s) / max(1.0, self.rx)
        v = (-dx * s + dy * c) / max(1.0, self.ry)
        return wrap_angle(math.atan2(v, u)), math.hypot(u, v)

    def polar_to_image(self, theta: float, r_norm: float = 1.0) -> tuple[float, float]:
        """Project canonical top-down `(theta, r_norm)` back into image pixel `(x, y)`."""
        u = r_norm * math.cos(theta) * self.rx
        v = r_norm * math.sin(theta) * self.ry
        c = math.cos(self.rot_rad)
        s = math.sin(self.rot_rad)
        return self.cx + (u * c - v * s), self.cy + (u * s + v * c)

    @property
    def tilt_deg(self) -> float:
        """Estimated camera elevation tilt in degrees (90 = pure overhead, 30 = oblique)."""
        ratio = min(self.rx, self.ry) / max(1.0, max(self.rx, self.ry))
        return math.degrees(math.asin(max(0.0, min(1.0, ratio))))

    def to_dict(self) -> dict[str, float]:
        return {
            "cx": round(self.cx, 2),
            "cy": round(self.cy, 2),
            "rx": round(self.rx, 2),
            "ry": round(self.ry, 2),
            "rot_rad": round(self.rot_rad, 4),
            "tilt_deg": round(self.tilt_deg, 1),
        }


@dataclass(frozen=True)
class DualEllipseGeometry:
    """Two-ring wheel geometry separating the elevated ball track from the inner pocket rotor."""

    outer_track: EllipseModel
    inner_rotor: EllipseModel
    width: int
    height: int
    confidence: float
    method: str = "auto_dual_ellipse"

    def to_dict(self) -> dict[str, Any]:
        return {
            "outer_track": self.outer_track.to_dict(),
            "inner_rotor": self.inner_rotor.to_dict(),
            "width": self.width,
            "height": self.height,
            "confidence": round(self.confidence, 3),
            "method": self.method,
            "estimated_camera_elevation_deg": round(self.outer_track.tilt_deg, 1),
        }


def fit_ellipse_from_rim_points(
    points: list[tuple[float, float]],
    *,
    fixed_rot_rad: float | None = None,
) -> EllipseModel:
    """Fit an ellipse to `>= 4` rim points via principal-axes conic least squares."""
    if len(points) < 4:
        raise ValueError("Need at least 4 rim points to fit an ellipse")
    n = float(len(points))
    cx = sum(p[0] for p in points) / n
    cy = sum(p[1] for p in points) / n
    if fixed_rot_rad is not None:
        rot = fixed_rot_rad
    else:
        sxx = sum((p[0] - cx) ** 2 for p in points) / n
        syy = sum((p[1] - cy) ** 2 for p in points) / n
        sxy = sum((p[0] - cx) * (p[1] - cy) for p in points) / n
        rot = 0.0 if abs(sxx - syy) < 1e-3 and abs(sxy) < 1e-3 else 0.5 * math.atan2(2.0 * sxy, sxx - syy)

    c = math.cos(rot)
    s = math.sin(rot)
    us = [(p[0] - cx) * c + (p[1] - cy) * s for p in points]
    vs = [-(p[0] - cx) * s + (p[1] - cy) * c for p in points]
    u2 = [u * u for u in us]
    v2 = [v * v for v in vs]
    a11 = sum(x * x for x in u2)
    a22 = sum(y * y for y in v2)
    a12 = sum(x * y for x, y in zip(u2, v2))
    b1 = sum(u2)
    b2 = sum(v2)
    det = a11 * a22 - a12 * a12
    if det > 1e-6:
        inv_rx2 = (a22 * b1 - a12 * b2) / det
        inv_ry2 = (a11 * b2 - a12 * b1) / det
        if inv_rx2 > 1e-7 and inv_ry2 > 1e-7:
            return EllipseModel(
                cx=cx, cy=cy, rx=math.sqrt(1.0 / inv_rx2), ry=math.sqrt(1.0 / inv_ry2), rot_rad=rot
            )
    rx = max(8.0, math.sqrt(2.0 * max(1.0, sum(u2) / n)))
    ry = max(8.0, math.sqrt(2.0 * max(1.0, sum(v2) / n)))
    return EllipseModel(cx=cx, cy=cy, rx=rx, ry=ry, rot_rad=rot)


def _fit_aligned_ellipse_with_center(
    points: list[tuple[float, float]],
    rot_rad: float,
    aspect_ry_over_rx: float,
    prior_center: tuple[float, float],
    prior_rx: float,
) -> EllipseModel:
    """Fit `(cx, cy, rx)` with known `(rot_rad, ry/rx)` — exact even on a partial ball arc!"""
    c = math.cos(rot_rad)
    s = math.sin(rot_rad)
    q = max(0.22, min(1.8, aspect_ry_over_rx))
    # Map points to stretched isotropic space where the target ellipse becomes a circle of radius `rx`
    iso: list[tuple[float, float]] = []
    for x, y in points:
        u = x * c + y * s
        v = (-x * s + y * c) / q
        iso.append((u, v))

    # Solve circle `u^2 + v^2 = 2*uc*u + 2*vc*v + d` via tiny 3x3 regularized linear system
    pcx, pcy = prior_center
    puc = pcx * c + pcy * s
    pvc = (-pcx * s + pcy * c) / q
    if len(iso) < 5:
        return EllipseModel(cx=pcx, cy=pcy, rx=prior_rx, ry=prior_rx * q, rot_rad=rot_rad)

    a = [[0.0] * 3 for _ in range(3)]
    b = [0.0] * 3
    for u, v in iso:
        du = u - puc
        dv = v - pvc
        rhs = du * du + dv * dv
        row = (2.0 * du, 2.0 * dv, 1.0)
        for i in range(3):
            b[i] += row[i] * rhs
            for j in range(3):
                a[i][j] += row[i] * row[j]
    # Gentle ridge toward prior center to stay rock-solid on partial arcs (<180 deg)
    reg_c = max(25.0, len(iso) * 1.5)
    a[0][0] += reg_c
    a[1][1] += reg_c
    a[2][2] += 1e-3

    # Gaussian elimination on 3x3
    aug = [a[i] + [b[i]] for i in range(3)]
    for col in range(3):
        piv = max(range(col, 3), key=lambda r: abs(aug[r][col]))
        if abs(aug[piv][col]) < 1e-9:
            return EllipseModel(cx=pcx, cy=pcy, rx=prior_rx, ry=prior_rx * q, rot_rad=rot_rad)
        aug[col], aug[piv] = aug[piv], aug[col]
        div = aug[col][col]
        for j in range(col, 4):
            aug[col][j] /= div
        for row in range(3):
            if row != col:
                f = aug[row][col]
                for j in range(col, 4):
                    aug[row][j] -= f * aug[col][j]

    duc, dvc, d = aug[0][3], aug[1][3], aug[2][3]
    r2 = d + duc * duc + dvc * dvc
    if r2 <= 64.0:
        return EllipseModel(cx=pcx, cy=pcy, rx=prior_rx, ry=prior_rx * q, rot_rad=rot_rad)
    rx = math.sqrt(r2)
    # Guard against wild outlier jumps
    if not (prior_rx * 0.72 <= rx <= prior_rx * 1.35) or math.hypot(duc, dvc * q) > prior_rx * 0.35:
        return EllipseModel(cx=pcx, cy=pcy, rx=prior_rx, ry=prior_rx * q, rot_rad=rot_rad)
    uc = puc + duc
    vc = (pvc + dvc) * q
    cx = uc * c - vc * s
    cy = uc * s + vc * c
    return EllipseModel(cx=cx, cy=cy, rx=rx, ry=rx * q, rot_rad=rot_rad)


def _image_to_rgb_array(img: Image.Image, target_w: int = 180) -> tuple[int, int, Any]:
    w, h = img.size
    if w > target_w:
        scale = target_w / float(w)
        tw = target_w
        th = max(2, int(round(h * scale)))
        small = img.resize((tw, th), Image.Resampling.BILINEAR).convert("RGB")
    else:
        tw, th = w, h
        small = img.convert("RGB")
    if _np is not None:
        return tw, th, _np.asarray(small, dtype=_np.float32)
    return tw, th, small.tobytes()


def detect_scene_cut(prev_rgb: Any, curr_rgb: Any) -> float:
    """Compute normalized inter-frame visual discontinuity in `[0, 1]`; >0.20 indicates a camera cut."""
    if _np is not None and isinstance(prev_rgb, _np.ndarray) and isinstance(curr_rgb, _np.ndarray):
        if prev_rgb.shape != curr_rgb.shape:
            return 1.0
        return float(_np.mean(_np.abs(curr_rgb[::4, ::4, :] - prev_rgb[::4, ::4, :])) / 255.0)
    n = min(len(prev_rgb), len(curr_rgb))
    if n < 30:
        return 0.0
    diff = 0
    count = 0
    for i in range(0, n, 12):
        d = prev_rgb[i] - curr_rgb[i]
        diff += d if d >= 0 else -d
        count += 1
    return (diff / float(max(1, count))) / 255.0


def _recent_pocket_ellipse(rgb: Any, changing: Any, sx: float, sy: float) -> EllipseModel | None:
    """镜头移动时，只用当前帧定位红黑格。历史帧只负责排除静止区域。"""
    np = _np
    red, green, blue = rgb.transpose(2, 0, 1)
    # 木质围栏偏橙。红格的绿、蓝分量更接近，且附近能看到黑格。
    pockets = (
        changing
        & (red > 99)
        & (red > 1.45 * green)
        & (red - np.maximum(green, blue) > 40)
        & (green - blue < 0.27 * (red - green))
    )
    dark = (red < 96) & (green < 96) & (blue < 96) & (red - green < 24)
    for axis in (0, 1):
        # 在标定缩略图上扩展六个像素，不让左右两端或上下两端相连。
        for step in (1, 2, 3):
            expanded = dark.copy()
            src, dst = dark.swapaxes(0, axis), expanded.swapaxes(0, axis)
            dst[step:] |= src[:-step]
            dst[:-step] |= src[step:]
            dark = expanded
    y, x = np.nonzero(pockets & dark)

    # 剔除与轮盘分离的筹码和记分牌。斜视时格子在水平方向的间隔更宽。
    for vertical, gap in ((True, 7), (False, 18)):
        coord = y if vertical else x
        counts = np.bincount(coord)
        occupied = np.flatnonzero(counts >= 2)
        if not len(occupied):
            return None
        groups = np.split(occupied, np.flatnonzero(np.diff(occupied) > gap) + 1)
        main = max(groups, key=lambda group: counts[group].sum())
        keep = (coord >= main[0]) & (coord <= main[-1])
        x, y = x[keep], y[keep]
    if len(x) < 50:
        return None

    keep = np.ones(len(x), dtype=bool)
    for trim in (5, 3, 2):
        x0, x1 = np.percentile(x[keep], [trim, 100 - trim])
        y0, y1 = np.percentile(y[keep], [trim, 100 - trim])
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        rx, ry = (x1 - x0) / 2, (y1 - y0) / 2
        if rx < 12 or ry < 7:
            return None
        u, v = (x - cx) / rx, (y - cy) / ry
        radius = np.hypot(u, v)
        keep = radius < 1.20
        if np.count_nonzero(keep) < 40:
            return None
    # 只接受分布在大部分圆周上的红黑格，拒绝局部反光和截断严重的画面。
    ring = (radius > 0.56) & (radius < 1.22)
    bins = (np.arctan2(v[ring], u[ring]) * (24 / TWO_PI)).astype(int) % 24
    if ring.mean() < 0.75 or np.count_nonzero(np.bincount(bins) >= 2) < 18:
        return None

    # 从各方向红格外沿拟合椭圆，避免用被遮挡的格子重心代替轮心。
    y, x = np.nonzero(pockets)
    u, v = (x - cx) / rx, (y - cy) / ry
    radius = np.hypot(u, v)
    bins = (np.arctan2(v, u) * (48 / TWO_PI)).astype(int) % 48
    ring = (radius > 0.60) & (radius < 1.25)
    edge = np.zeros(48)
    np.maximum.at(edge, bins[ring], radius[ring])
    rim = ring & (radius >= edge[bins] - 0.04)
    u, v = u[rim], v[rim]
    matrix = np.column_stack((u * u, v * v, u, v))
    (a, b, c, d), _, rank, _ = np.linalg.lstsq(matrix, np.ones(len(u)), rcond=None)
    if rank < 4 or min(a, b) <= 0:
        return None
    dx, dy = -c / (2 * a), -d / (2 * b)
    if math.hypot(dx, dy) > 0.20:
        return None
    k = 1 + a * dx * dx + b * dy * dy
    return EllipseModel(
        cx=float((cx + dx * rx + 0.5) * sx),
        cy=float((cy + dy * ry + 0.5) * sy),
        rx=float(rx * math.sqrt(k / a) * sx),
        ry=float(ry * math.sqrt(k / b) * sy),
    )


class ViewNormalizer:
    """Auto-calibrates arbitrary camera perspectives into canonical DualEllipseGeometry."""

    def __init__(
        self,
        *,
        manual_outer_points: list[tuple[float, float]] | None = None,
        manual_inner_points: list[tuple[float, float]] | None = None,
        rotor_radius_ratio: float = 0.72,
        motion: bool = False,
    ):
        self.motion = motion
        self.manual_outer_points = manual_outer_points
        self.manual_inner_points = manual_inner_points
        self.rotor_radius_ratio = rotor_radius_ratio

    def calibrate_from_window(self, frames: list[Image.Image]) -> DualEllipseGeometry:
        """Fit wheel ellipses from a strictly causal window of frames (no future lookahead)."""
        if not frames:
            raise ValueError("Cannot calibrate ViewNormalizer with zero frames")
        w, h = frames[0].size

        if self.manual_outer_points and len(self.manual_outer_points) >= 4:
            outer = fit_ellipse_from_rim_points(self.manual_outer_points)
            if self.manual_inner_points and len(self.manual_inner_points) >= 4:
                inner = fit_ellipse_from_rim_points(self.manual_inner_points)
            else:
                inner = EllipseModel(
                    cx=outer.cx,
                    cy=outer.cy,
                    rx=outer.rx * self.rotor_radius_ratio,
                    ry=outer.ry * self.rotor_radius_ratio,
                    rot_rad=outer.rot_rad,
                )
            return DualEllipseGeometry(outer, inner, w, h, 0.98, "manual_points")

        grids = [_image_to_rgb_array(im, target_w=220) for im in frames]
        tw, th = grids[0][0], grids[0][1]
        sx = w / float(tw)
        sy = h / float(th)

        if _np is not None and len(grids) >= 2:
            return self._calibrate_numpy(grids, w, h, tw, th, sx, sy)
        return self._calibrate_fallback(w, h)

    def _calibrate_fallback(self, w: int, h: int) -> DualEllipseGeometry:
        r = min(w, h) * 0.38
        outer = EllipseModel(cx=w * 0.5, cy=h * 0.5, rx=r, ry=r, rot_rad=0.0)
        inner = EllipseModel(
            cx=w * 0.5,
            cy=h * 0.5,
            rx=r * self.rotor_radius_ratio,
            ry=r * self.rotor_radius_ratio,
            rot_rad=0.0,
        )
        return DualEllipseGeometry(outer, inner, w, h, 0.35, "centered_fallback")

    def _moving_geometry(self, inner: EllipseModel, w: int, h: int) -> DualEllipseGeometry:
        # 外圈可能超出画面。保留实际长短轴比例，不能用画面高度压扁外圈。
        outer = EllipseModel(
            inner.cx,
            inner.cy,
            inner.rx / self.rotor_radius_ratio,
            inner.ry / self.rotor_radius_ratio,
            inner.rot_rad,
        )
        return DualEllipseGeometry(outer, inner, w, h, 0.85, "moving_pockets")

    def _calibrate_numpy(
        self,
        grids: list[tuple[int, int, Any]],
        w: int,
        h: int,
        tw: int,
        th: int,
        sx: float,
        sy: float,
    ) -> DualEllipseGeometry:
        np = _np
        stack = np.stack([g[2] for g in grids], axis=0)  # (N, th, tw, 3)
        if self.motion:
            # 循环经过红格和黑格的区域能排除静态网页以及轮盘外的手部动作。
            red, green, blue = stack.transpose(3, 0, 1, 2)
            vivid = (red - np.maximum(green, blue) > 32) & (red > green * 1.65) & (red > 56)
            moving = np.ptp(red, axis=0) > 36
            changing = vivid.any(axis=0) & moving
            ys, xs = np.nonzero(changing)
            if len(xs) < 50:
                return self._calibrate_fallback(w, h)
            x0, x1 = np.percentile(xs, [2, 98])
            y0, y1 = np.percentile(ys, [2, 98])
            radius = np.hypot((2 * xs - x1 - x0) / max(1, x1 - x0), (2 * ys - y1 - y0) / max(1, y1 - y0))
            if np.mean((radius > 0.62) & (radius < 1.20)) < 0.86:
                recent = _recent_pocket_ellipse(stack[-1], moving, sx, sy)
                if recent is not None:
                    return self._moving_geometry(recent, w, h)
                return self._calibrate_fallback(w, h)
            rotor_mask = changing
            rotor_mask[ys[radius > 1.12], xs[radius > 1.12]] = False
        else:
            # 非运动模式依靠连续帧差定位轮盘。
            diffs = np.mean(np.abs(stack[1:] - stack[:-1]), axis=3)
            active_hits = np.sum(diffs > 14.0, axis=0)
            min_hits = max(2, int(round((len(grids) - 1) * 0.16)))
            rotor_mask = active_hits >= min_hits
            if int(np.sum(rotor_mask)) < 40:
                motion_sum = np.sum(diffs, axis=0)
                mmax = float(np.max(motion_sum))
                if mmax <= 5.0:
                    return self._calibrate_fallback(w, h)
                rotor_mask = motion_sum >= mmax * 0.25

        ys_i, xs_i = np.nonzero(rotor_mask)
        if len(xs_i) < 25:
            return self._calibrate_fallback(w, h)
        xs = (xs_i.astype(np.float64) + 0.5) * sx
        ys = (ys_i.astype(np.float64) + 0.5) * sy

        # Robust center from bounding-box midpoint (immune to asymmetric single-side highlights)
        cx_est = 0.5 * (float(np.percentile(xs, 2)) + float(np.percentile(xs, 98)))
        cy_est = 0.5 * (float(np.percentile(ys, 2)) + float(np.percentile(ys, 98)))

        # Extract 36 angular-sector outer rim points of the spinning rotor disk
        dx = xs - cx_est
        dy = ys - cy_est
        angs = np.mod(np.arctan2(dy, dx), TWO_PI)
        rads = np.hypot(dx, dy)
        rim_pts: list[tuple[float, float]] = []
        n_bins = 36
        for b in range(n_bins):
            a0 = TWO_PI * b / n_bins
            a1 = TWO_PI * (b + 1) / n_bins
            in_bin = (angs >= a0) & (angs < a1)
            if int(np.sum(in_bin)) >= 2:
                b_rads = rads[in_bin]
                # 95th percentile radius cleanly captures the exact pocket outer rim
                r95 = float(np.percentile(b_rads, 95))
                idx_best = int(np.argmin(np.abs(b_rads - r95)))
                bx = float(xs[in_bin][idx_best])
                by = float(ys[in_bin][idx_best])
                rim_pts.append((bx, by))

        if len(rim_pts) >= 12:
            inner = fit_ellipse_from_rim_points(rim_pts)
        else:
            rx_f = max(w * 0.1, 0.5 * (float(np.percentile(xs, 98)) - float(np.percentile(xs, 2))))
            ry_f = max(h * 0.1, 0.5 * (float(np.percentile(ys, 98)) - float(np.percentile(ys, 2))))
            inner = EllipseModel(cx=cx_est, cy=cy_est, rx=rx_f, ry=ry_f, rot_rad=0.0)

        if self.motion:
            return self._moving_geometry(inner, w, h)

        # Stage 2: Locate bright moving ball centroids strictly OUTSIDE `inner_rotor`
        # to fit the elevated `outer_track` independently (eliminates height parallax!).
        luma_stack = 0.299 * stack[:, :, :, 0] + 0.587 * stack[:, :, :, 1] + 0.114 * stack[:, :, :, 2]
        sat_stack = np.max(stack, axis=3) - np.min(stack, axis=3)
        med_luma = np.median(luma_stack, axis=0)

        yy_grid, xx_grid = np.mgrid[0:th, 0:tw]
        px_grid = (xx_grid.astype(np.float64) + 0.5) * sx
        py_grid = (yy_grid.astype(np.float64) + 0.5) * sy
        c = math.cos(inner.rot_rad)
        s = math.sin(inner.rot_rad)
        u_in = ((px_grid - inner.cx) * c + (py_grid - inner.cy) * s) / max(1.0, inner.rx)
        v_in = (-(px_grid - inner.cx) * s + (py_grid - inner.cy) * c) / max(1.0, inner.ry)
        r_in = np.hypot(u_in, v_in)
        outside_ring = (r_in >= 1.10) & (r_in <= 1.72)

        ball_arc_pts: list[tuple[float, float]] = []
        for k in range(len(grids)):
            diff_pos = luma_stack[k] - med_luma
            mask = outside_ring & (diff_pos > 24.0) & (luma_stack[k] > 148.0) & (sat_stack[k] < 85.0)
            if int(np.sum(mask)) >= 1:
                scores = diff_pos[mask] * (luma_stack[k][mask] / 255.0)
                by_arr = py_grid[mask]
                bx_arr = px_grid[mask]
                peak_i = int(np.argmax(scores))
                pkx, pky = float(bx_arr[peak_i]), float(by_arr[peak_i])
                near = np.hypot(bx_arr - pkx, by_arr - pky) <= max(inner.rx, inner.ry) * 0.12
                w_n = scores[near]
                bx = float(np.sum(bx_arr[near] * w_n) / np.sum(w_n))
                by = float(np.sum(by_arr[near] * w_n) / np.sum(w_n))
                ball_arc_pts.append((bx, by))

        prior_rx = min(w * 0.49, inner.rx / self.rotor_radius_ratio)
        aspect = inner.ry / max(1.0, inner.rx)
        if len(ball_arc_pts) >= 5:
            outer = _fit_aligned_ellipse_with_center(
                ball_arc_pts,
                rot_rad=inner.rot_rad,
                aspect_ry_over_rx=aspect,
                prior_center=(inner.cx, inner.cy),
                prior_rx=prior_rx,
            )
            outer = EllipseModel(
                cx=outer.cx,
                cy=outer.cy,
                rx=min(w * 0.495, outer.rx / 0.96),
                ry=min(h * 0.495, outer.ry / 0.96),
                rot_rad=outer.rot_rad,
            )
            return DualEllipseGeometry(outer, inner, w, h, 0.93, "auto_dual_ellipse")

        outer = EllipseModel(
            cx=inner.cx,
            cy=inner.cy,
            rx=min(w * 0.495, prior_rx),
            ry=min(h * 0.495, inner.ry / self.rotor_radius_ratio),
            rot_rad=inner.rot_rad,
        )
        return DualEllipseGeometry(outer, inner, w, h, 0.82, "auto_rotor_scaled")


def _isolated_track_ball(
    mask: Any,
    luma: Any,
    sat: Any,
    rg: Any,
    radius: Any,
    angles: Any,
    inner: EllipseModel,
    scale: float,
) -> Any:
    """大范围运动时，保留暗色球道上孤立的亮斑，排除连片的镜面反光。"""
    np = _np
    # 大面积亮区中只核对外轨附近的白球。暗处的球可能偏黄，强光下偏金色的亮斑通常来自转轴。
    pale = (sat < 23) | ((luma < 184) & (sat < 58) & (rg < 15))
    y, x = np.nonzero(mask & (radius >= 0.97) & (radius <= 1.20) & (luma > 90) & pale)
    isolated = np.zeros_like(mask)
    if len(x) < 3:
        return isolated

    def sample(dx: Any, dy: Any) -> Any:
        cols = np.clip(x + np.rint(dx).astype(int), 0, luma.shape[1] - 1)
        rows = np.clip(y + np.rint(dy).astype(int), 0, luma.shape[0] - 1)
        return luma[rows, cols]

    # 沿椭圆切线向两侧采样，确认亮斑两侧都是暗色球道。
    t = angles[y, x]
    du, dv = -np.sin(t) * inner.rx * scale, np.cos(t) * inner.ry * scale
    c, s = math.cos(inner.rot_rad), math.sin(inner.rot_rad)
    dx, dy = c * du - s * dv, s * du + c * dv
    sides = np.mean([sample(k * dx, k * dy) for k in (-0.22, -0.15, -0.09, 0.09, 0.15, 0.22)], axis=0)

    # 再检查周围八个位置，排除跨过球道的长条和亮边。
    size = max(3.0, inner.rx * scale * 0.07)
    surround = np.stack(
        [sample(size * math.cos(i * math.pi / 4), size * math.sin(i * math.pi / 4)) for i in range(8)]
    )
    bg = surround.mean(axis=0)
    contrast = luma[y, x] - bg
    valid = (sides < 50) & (bg < 65) & (contrast > 72) & ((surround > 100).sum(axis=0) <= 2)
    if np.count_nonzero(valid) < 3:
        return isolated
    y, x, scores = y[valid], x[valid], contrast[valid]
    # 单个亮点不能盖过一组相邻的球像素。
    peak = int(scores.argmax())
    near = (x - x[peak]) ** 2 + (y - y[peak]) ** 2 <= size**2
    if np.count_nonzero(near) >= 3 and scores[near].sum() >= 0.4 * scores.sum():
        isolated[y[near], x[near]] = True
    return isolated


def _zero_sector(rgb: Any, angles: Any) -> tuple[Any, int]:
    """按角度区分零号格和反光。双零盘的 0 夹在两黑格之间，00 夹在两红格之间。"""
    np = _np
    red, green, blue = rgb.T
    excess = green - np.maximum(red, blue)
    valid = (green > 23) & (excess >= 5)
    empty = np.zeros_like(valid)
    if np.count_nonzero(valid) < 3:
        return empty, 0

    # 每格约占四个小区间。循环相加也能找到横跨角度起点的格子。
    bins = 152
    index = (angles * (bins / TWO_PI)).astype(int) % bins

    def support(weights: Any) -> Any:
        hist = np.bincount(index, weights, minlength=bins)
        return sum(np.roll(hist, offset) for offset in range(-2, 3))

    def near(center: int) -> Any:
        return valid & (np.abs((index - center + bins // 2) % bins - bins // 2) <= 3)

    weights = np.where(valid, excess**2, 0)
    mass = support(weights)
    first = int(mass.argmax())
    distance = np.abs((np.arange(bins) - first + bins // 2) % bins - bins // 2)
    second = int(np.argmax(np.where(distance > 8, mass, -1)))
    share = mass[first] / weights.sum()
    ratio = mass[second] / mass[first]
    if (
        distance[second] >= bins // 2 - 4
        and ratio >= 0.10
        and share * (1 + ratio) >= 0.62
        and np.count_nonzero(near(first)) >= 3
        and np.count_nonzero(near(second)) >= 3
        and float(np.median(excess[near(second)])) >= 10.0
    ):
        reds = support(np.maximum(0, red - np.maximum(green, blue) - 25))

        def neighbors(i: int) -> float:
            return float(reds[(i - 4) % bins] + reds[(i + 4) % bins])

        contrast = neighbors(second) - neighbors(first)
        if abs(contrast) <= 0.32 * reds.max():
            if ratio < 0.14 and share >= 0.55:
                return near(first), 37
            return empty, 0
        zero = first if contrast > 0 else second
        if np.count_nonzero(near(zero)) >= 3:
            return near(zero), 38
    # 单零盘仅允许一个占明显优势的峰，整圈偏绿或多个相近的峰都不作为基准。
    if share >= 0.42 and ratio < 0.36 and np.count_nonzero(near(first)) >= 3:
        return near(first), 37
    return empty, 0


class RouletteFrameTracker:
    """Strictly causal ball + green-zero rotor tracker in normalized polar coordinates.

    Supports both:
    - Classic zero-model pixel-diff + green-excess tracking (`detector=None`, default fallback)
    - Phase 2 CoreML YOLOv8-nano 2-class (`ball`, `zero_pocket`) hybrid causal tracking with
      ROI-cropped ANE inference, static-glare motion gating, and closed-loop ellipse refinement.
    """

    def __init__(
        self,
        geometry: DualEllipseGeometry,
        *,
        work_width: int = 220,
        detector: RouletteObjectDetector | None = None,
        use_vision: bool = False,
        conf_threshold: float = 0.16,
        motion: bool = False,
    ):
        self.geometry = geometry
        self.motion = motion
        self.work_width = max(work_width, 384) if motion else work_width
        self.detector = detector
        self.use_vision = bool(use_vision)
        self.conf_threshold = conf_threshold
        self._vision_ball = VisionPatchTracker(accurate=True, max_edge=480) if self.use_vision else None
        self._vision_zero = VisionPatchTracker(accurate=False, max_edge=480) if self.use_vision else None
        self._bg_luma: Any = None
        self._prev_rgb: Any = None
        self._diff_hist: list[float] = []
        self._grid_cache: tuple[int, int, int, int, Any, Any, Any, Any, Any, Any] | None = None
        self._last_ball_theta: float | None = None
        self._last_ball_t: float | None = None
        self._ball_omega_est: float | None = None
        self._last_rotor_theta: float | None = None
        self._double_votes = 0
        self._single_votes = 0
        self._wheel_pockets = 37
        self._last_rotor_t: float | None = None
        self._rotor_omega_est: float | None = None
        self._coreml_ball_arc_pts: list[tuple[float, float]] = []
        self._coreml_zero_arc_pts: list[tuple[float, float]] = []
        self._coreml_outer_refined: bool = False
        self._coreml_inner_refined: bool = False
        self.last_inference_ms: float = 0.0
        self.inference_ms_samples: list[float] = []

    def update_geometry(self, geometry: DualEllipseGeometry) -> None:
        self.geometry = geometry
        self._bg_luma = None
        self._grid_cache = None
        self._last_ball_theta = None
        self._last_rotor_theta = None
        self._double_votes = 0
        self._single_votes = 0
        self._wheel_pockets = 37
        self._coreml_ball_arc_pts.clear()
        self._coreml_zero_arc_pts.clear()
        self._coreml_outer_refined = False
        self._coreml_inner_refined = False
        if self._vision_ball is not None:
            self._vision_ball.reset()
        if self._vision_zero is not None:
            self._vision_zero.reset()

    def _compute_wheel_roi(self, w: int, h: int) -> tuple[float, float, float, float] | None:
        """Compute tight square-ish wheel ROI so small browser-window wheels keep full 512px resolution."""
        if self.geometry.confidence < 0.45:
            return None
        outer = self.geometry.outer_track
        c = math.cos(outer.rot_rad)
        s = math.sin(outer.rot_rad)
        half_w = math.hypot(outer.rx * c, outer.ry * s) * 1.28
        half_h = math.hypot(outer.rx * s, outer.ry * c) * 1.28
        half = max(half_w, half_h, 64.0)
        if half * 2.0 >= max(w, h) * 0.90:
            return None
        x0 = max(0.0, outer.cx - half)
        y0 = max(0.0, outer.cy - half)
        x1 = min(float(w), outer.cx + half)
        y1 = min(float(h), outer.cy + half)
        if (x1 - x0) < 48.0 or (y1 - y0) < 48.0:
            return None
        return (x0, y0, x1, y1)

    def _maybe_refine_geometry_from_coreml(self) -> None:
        """Strictly causal closed-loop ellipse refinement from clean CoreML ball/zero arcs."""
        # 1. Refine inner_rotor from clean green-zero detections once they span >= 170 deg
        if not self._coreml_inner_refined and len(self._coreml_zero_arc_pts) >= 14:
            pts = self._coreml_zero_arc_pts
            inner_prev = self.geometry.inner_rotor
            angs = [inner_prev.image_to_polar(x, y)[0] for x, y in pts]
            # Check circular coverage via angular spread
            sorted_a = sorted(angs)
            gaps = [(sorted_a[(i + 1) % len(sorted_a)] - sorted_a[i]) % TWO_PI for i in range(len(sorted_a))]
            coverage = TWO_PI - max(gaps)
            if coverage >= 2.95:  # >= 170 degrees
                try:
                    fitted_in = fit_ellipse_from_rim_points(pts)
                    if (
                        min(fitted_in.rx, fitted_in.ry) >= 16.0
                        and max(fitted_in.rx, fitted_in.ry)
                        <= max(self.geometry.width, self.geometry.height) * 0.49
                    ):
                        # Scale slightly outward from pocket center to pocket outer rim (~1.08x)
                        new_inner = EllipseModel(
                            cx=fitted_in.cx,
                            cy=fitted_in.cy,
                            rx=fitted_in.rx * 1.06,
                            ry=fitted_in.ry * 1.06,
                            rot_rad=fitted_in.rot_rad,
                        )
                        self.geometry = DualEllipseGeometry(
                            outer_track=self.geometry.outer_track,
                            inner_rotor=new_inner,
                            width=self.geometry.width,
                            height=self.geometry.height,
                            confidence=max(self.geometry.confidence, 0.94),
                            method="coreml_dual_refined",
                        )
                        self._grid_cache = None
                        self._coreml_inner_refined = True
                except ValueError:
                    pass

        # 2. Refine outer_track directly from high-confidence CoreML ball detections
        if not self._coreml_outer_refined and len(self._coreml_ball_arc_pts) >= 12:
            pts = self._coreml_ball_arc_pts
            outer_prev = self.geometry.outer_track
            angs = [outer_prev.image_to_polar(x, y)[0] for x, y in pts]
            sorted_a = sorted(angs)
            gaps = [(sorted_a[(i + 1) % len(sorted_a)] - sorted_a[i]) % TWO_PI for i in range(len(sorted_a))]
            coverage = TWO_PI - max(gaps)
            if coverage >= 2.45:  # >= 140 degrees
                try:
                    if coverage >= 3.8:
                        fitted_out = fit_ellipse_from_rim_points(pts)
                    else:
                        inner = self.geometry.inner_rotor
                        fitted_out = _fit_aligned_ellipse_with_center(
                            pts,
                            rot_rad=inner.rot_rad,
                            aspect_ry_over_rx=inner.ry / max(1.0, inner.rx),
                            prior_center=(outer_prev.cx, outer_prev.cy),
                            prior_rx=outer_prev.rx * 0.96,
                        )
                    if (
                        min(fitted_out.rx, fitted_out.ry) >= 22.0
                        and max(fitted_out.rx, fitted_out.ry)
                        <= max(self.geometry.width, self.geometry.height) * 0.50
                    ):
                        new_outer = EllipseModel(
                            cx=fitted_out.cx,
                            cy=fitted_out.cy,
                            rx=min(self.geometry.width * 0.495, fitted_out.rx / 0.96),
                            ry=min(self.geometry.height * 0.495, fitted_out.ry / 0.96),
                            rot_rad=fitted_out.rot_rad,
                        )
                        self.geometry = DualEllipseGeometry(
                            outer_track=new_outer,
                            inner_rotor=self.geometry.inner_rotor,
                            width=self.geometry.width,
                            height=self.geometry.height,
                            confidence=max(self.geometry.confidence, 0.96),
                            method="coreml_dual_refined",
                        )
                        self._grid_cache = None
                        self._coreml_outer_refined = True
                except ValueError:
                    pass

    def _observe_coreml(
        self,
        t: float,
        frame_index: int,
        image: Image.Image,
        w: int,
        h: int,
        tw: int,
        th: int,
        rgb: Any,
        scene_cut: bool,
        audio: AudioFrameFeatures | None,
    ) -> FrameObservation:
        assert self.detector is not None
        np = _np
        luma = (
            (0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2])
            if (np is not None and isinstance(rgb, np.ndarray))
            else None
        )
        if luma is not None and (self._bg_luma is None or self._bg_luma.shape != luma.shape or scene_cut):
            self._bg_luma = luma.copy()
            if scene_cut:
                return FrameObservation(
                    t=t,
                    frame_index=frame_index,
                    audio_rms=audio.rms if audio else 0.0,
                    audio_hf_ratio=audio.hf_ratio if audio else 0.0,
                    audio_impulse=audio.impulse if audio else 0.0,
                    audio_cadence_hz=audio.cadence_hz if audio else 0.0,
                    scene_cut=True,
                    geom_confidence=self.geometry.confidence,
                )

        roi = self._compute_wheel_roi(w, h)
        dets: FrameDetections = self.detector.detect(image, roi_box=roi, conf_threshold=self.conf_threshold)
        # If tight ROI missed both objects on an early frame, retry once full-frame to recover lock
        if roi is not None and not dets.balls and not dets.zeros and frame_index < 40:
            dets = self.detector.detect(image, roi_box=None, conf_threshold=self.conf_threshold)

        self.last_inference_ms = dets.inference_ms
        if dets.inference_ms > 0.0:
            self.inference_ms_samples.append(dets.inference_ms)
            if len(self.inference_ms_samples) > 200:
                self.inference_ms_samples.pop(0)

        outer = self.geometry.outer_track
        inner = self.geometry.inner_rotor

        # Causal motion prediction priors
        pred_ball_theta: float | None = None
        if (
            self._last_ball_theta is not None
            and self._last_ball_t is not None
            and self._ball_omega_est is not None
            and (t - self._last_ball_t) < 0.45
        ):
            pred_ball_theta = wrap_angle(
                self._last_ball_theta + self._ball_omega_est * max(0.0, t - self._last_ball_t)
            )

        pred_rotor_theta: float | None = None
        if (
            self._last_rotor_theta is not None
            and self._last_rotor_t is not None
            and self._rotor_omega_est is not None
            and (t - self._last_rotor_t) < 0.75
        ):
            pred_rotor_theta = wrap_angle(
                self._last_rotor_theta + self._rotor_omega_est * max(0.0, t - self._last_rotor_t)
            )

        # Helper to measure local temporal foreground motion inside a candidate box (suppresses static glare!)
        def box_motion_score(box: DetectedBox) -> float:
            if luma is None or self._bg_luma is None or np is None:
                return 0.5
            sx = tw / float(max(1, w))
            sy = th / float(max(1, h))
            ix0 = max(0, int(math.floor(box.x1 * sx)) - 1)
            iy0 = max(0, int(math.floor(box.y1 * sy)) - 1)
            ix1 = min(tw, int(math.ceil(box.x2 * sx)) + 1)
            iy1 = min(th, int(math.ceil(box.y2 * sy)) + 1)
            if ix1 <= ix0 or iy1 <= iy0:
                return 0.0
            patch_diff = np.abs(luma[iy0:iy1, ix0:ix1] - self._bg_luma[iy0:iy1, ix0:ix1])
            return float(np.max(patch_diff)) / 65.0

        # 1. Select best `ball` from CoreML detections using semantic conf + motion + kinematic gate
        ball_angle: float | None = None
        ball_r: float | None = None
        ball_conf = 0.0
        best_ball_xy: tuple[float, float] | None = None

        best_ball_cand: tuple[float, DetectedBox, float, float] | None = None
        for b in dets.balls:
            b_th, b_rn = outer.image_to_polar(b.cx, b.cy)
            if not (0.28 <= b_rn <= 1.32):
                continue
            mot = box_motion_score(b)
            # Suppress weak static-glare candidates; keep high-confidence balls even when nearly settled
            if b.confidence < 0.42 and mot < 0.14:
                continue
            ann_w = 1.25 if (0.78 <= b_rn <= 1.15) else 0.85
            kin_w = 1.0
            if pred_ball_theta is not None:
                d_ang = abs(angle_diff(b_th, pred_ball_theta))
                kin_w = 1.45 - 0.30 * d_ang if d_ang < 1.35 else 0.55
            mot_w = 0.85 + 0.35 * min(1.5, mot)
            sc = b.confidence * ann_w * kin_w * mot_w
            if best_ball_cand is None or sc > best_ball_cand[0]:
                best_ball_cand = (sc, b, b_th, b_rn)

        if best_ball_cand is not None:
            _, b, ball_angle, ball_r = best_ball_cand
            bx, by = b.cx, b.cy
            best_ball_xy = (round(bx, 1), round(by, 1))
            ball_conf = min(1.0, b.confidence)
            if self._last_ball_theta is not None and self._last_ball_t is not None:
                dt = t - self._last_ball_t
                if 0.005 < dt < 0.35:
                    inst = angle_diff(ball_angle, self._last_ball_theta) / dt
                    if abs(inst) < 30.0:
                        self._ball_omega_est = (
                            inst
                            if self._ball_omega_est is None
                            else 0.65 * self._ball_omega_est + 0.35 * inst
                        )
            self._last_ball_theta = ball_angle
            self._last_ball_t = t
            # Collect clean fast outer-track ball positions for closed-loop outer-ellipse refinement
            if (
                not self._coreml_outer_refined
                and b.confidence >= 0.38
                and 0.78 <= ball_r <= 1.20
                and (self._ball_omega_est is None or abs(self._ball_omega_est) >= 1.8)
            ):
                self._coreml_ball_arc_pts.append((bx, by))

        # 2. Select best `zero_pocket` from CoreML detections using semantic conf + constant-omega gate
        rotor_angle: float | None = None
        rotor_conf = 0.0
        rotor_xy: tuple[float, float] | None = None

        best_zero_cand: tuple[float, DetectedBox, float, float] | None = None
        for z in dets.zeros:
            z_th, z_rn = inner.image_to_polar(z.cx, z.cy)
            if not (0.35 <= z_rn <= 1.28):
                continue
            kin_w = 1.0
            if pred_rotor_theta is not None:
                d_ang = abs(angle_diff(z_th, pred_rotor_theta))
                kin_w = 1.40 - 0.35 * d_ang if d_ang < 0.90 else 0.50
            sc = z.confidence * kin_w
            if best_zero_cand is None or sc > best_zero_cand[0]:
                best_zero_cand = (sc, z, z_th, z_rn)

        if best_zero_cand is not None:
            _, z, rotor_angle, _ = best_zero_cand
            rotor_conf = min(1.0, z.confidence)
            rotor_xy = (round(z.cx, 1), round(z.cy, 1))
            if self._last_rotor_theta is not None and self._last_rotor_t is not None:
                dt = t - self._last_rotor_t
                if 0.005 < dt < 0.55:
                    inst_r = angle_diff(rotor_angle, self._last_rotor_theta) / dt
                    if abs(inst_r) < 10.0:
                        self._rotor_omega_est = (
                            inst_r
                            if self._rotor_omega_est is None
                            else 0.75 * self._rotor_omega_est + 0.25 * inst_r
                        )
            self._last_rotor_theta = rotor_angle
            self._last_rotor_t = t
            if not self._coreml_inner_refined and z.confidence >= 0.38:
                self._coreml_zero_arc_pts.append((z.cx, z.cy))

        self._maybe_refine_geometry_from_coreml()

        if luma is not None and self._bg_luma is not None:
            self._bg_luma = 0.92 * self._bg_luma + 0.08 * luma

        return FrameObservation(
            t=t,
            frame_index=frame_index,
            ball_angle=ball_angle,
            ball_radius_norm=ball_r,
            ball_confidence=round(ball_conf, 3),
            rotor_angle=rotor_angle,
            rotor_confidence=round(rotor_conf, 3),
            audio_rms=audio.rms if audio else 0.0,
            audio_hf_ratio=audio.hf_ratio if audio else 0.0,
            audio_impulse=audio.impulse if audio else 0.0,
            audio_cadence_hz=audio.cadence_hz if audio else 0.0,
            scene_cut=scene_cut,
            geom_confidence=self.geometry.confidence,
            ball_xy=best_ball_xy,
            rotor_zero_xy=rotor_xy,
            tracker_backend="coreml_ane",
        )

    def _ensure_polar_grids(self, w: int, h: int, tw: int, th: int) -> tuple[Any, Any, Any, Any, Any, Any]:
        if self._grid_cache is not None and self._grid_cache[:4] == (w, h, tw, th):
            return self._grid_cache[4:]
        np = _np
        sx = w / float(tw)
        sy = h / float(th)
        yy, xx = np.mgrid[0:th, 0:tw]
        px = (xx.astype(np.float32) + 0.5) * sx
        py = (yy.astype(np.float32) + 0.5) * sy

        outer = self.geometry.outer_track
        inner = self.geometry.inner_rotor

        co, so = math.cos(outer.rot_rad), math.sin(outer.rot_rad)
        uo = ((px - outer.cx) * co + (py - outer.cy) * so) / max(1.0, outer.rx)
        vo = (-(px - outer.cx) * so + (py - outer.cy) * co) / max(1.0, outer.ry)
        rn_o = np.hypot(uo, vo)
        th_o = np.mod(np.arctan2(vo, uo), TWO_PI)

        ci, si = math.cos(inner.rot_rad), math.sin(inner.rot_rad)
        ui = ((px - inner.cx) * ci + (py - inner.cy) * si) / max(1.0, inner.rx)
        vi = (-(px - inner.cx) * si + (py - inner.cy) * ci) / max(1.0, inner.ry)
        rn_i = np.hypot(ui, vi)
        th_i = np.mod(np.arctan2(vi, ui), TWO_PI)

        self._grid_cache = (w, h, tw, th, px, py, rn_o, th_o, rn_i, th_i)
        return px, py, rn_o, th_o, rn_i, th_i

    def observe_frame(
        self,
        t: float,
        frame_index: int,
        image: Image.Image,
        audio: AudioFrameFeatures | None = None,
    ) -> FrameObservation:
        """Process frame `t` strictly causally (uses only running EMA background from `<= t`)."""
        w, h = image.size
        tw, th, rgb = _image_to_rgb_array(image, target_w=self.work_width)
        cut_score = detect_scene_cut(self._prev_rgb, rgb) if self._prev_rgb is not None else 0.0
        # Adaptive relative scene-cut detection catches both bright flash cuts AND dark framing/zoom cuts!
        base_diff = (
            sorted(self._diff_hist[-20:])[len(self._diff_hist[-20:]) // 2]
            if len(self._diff_hist) >= 5
            else 0.05
        )
        scene_cut = bool(cut_score > 0.16 or (cut_score > 0.045 and cut_score > max(0.045, base_diff * 3.0)))
        if not scene_cut and self._prev_rgb is not None:
            self._diff_hist.append(cut_score)
            if len(self._diff_hist) > 40:
                self._diff_hist.pop(0)
        self._prev_rgb = rgb

        if self.detector is not None and self.detector.available:
            return self._observe_coreml(t, frame_index, image, w, h, tw, th, rgb, scene_cut, audio)
        if (
            self.use_vision
            and self._vision_ball is not None
            and self._vision_ball.available
            and _np is not None
            and isinstance(rgb, _np.ndarray)
        ):
            return self._observe_vision_hybrid(t, frame_index, image, w, h, tw, th, rgb, scene_cut, audio)
        if _np is not None and isinstance(rgb, _np.ndarray):
            return self._observe_numpy(t, frame_index, w, h, tw, th, rgb, scene_cut, audio)
        return self._observe_pure_python(t, frame_index, w, h, tw, th, rgb, scene_cut, audio)

    def _observe_vision_hybrid(
        self,
        t: float,
        frame_index: int,
        image: Image.Image,
        w: int,
        h: int,
        tw: int,
        th: int,
        rgb: Any,
        scene_cut: bool,
        audio: AudioFrameFeatures | None,
    ) -> FrameObservation:
        """Scheme B: Zero-shot native Apple Vision VNTrackObjectRequest + caption-safe kinematic re-anchoring."""
        assert self._vision_ball is not None and self._vision_zero is not None
        np = _np
        luma = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]

        if self._bg_luma is None or self._bg_luma.shape != luma.shape or scene_cut:
            self._bg_luma = luma.copy()
            self._vision_ball.reset()
            self._vision_zero.reset()
            return FrameObservation(
                t=t,
                frame_index=frame_index,
                audio_rms=audio.rms if audio else 0.0,
                audio_hf_ratio=audio.hf_ratio if audio else 0.0,
                audio_impulse=audio.impulse if audio else 0.0,
                audio_cadence_hz=audio.cadence_hz if audio else 0.0,
                scene_cut=scene_cut,
                geom_confidence=self.geometry.confidence,
                tracker_backend="vision_zero_shot",
            )

        px, py, rn_o, th_o, rn_i, th_i = self._ensure_polar_grids(w, h, tw, th)
        diff_pos = luma - self._bg_luma
        sat = np.max(rgb, axis=2) - np.min(rgb, axis=2)
        safe_hud = compute_caption_hud_exclusion_mask(rgb, luma)
        outer = self.geometry.outer_track
        inner = self.geometry.inner_rotor
        sx_inv = tw / float(max(1, w))
        sy_inv = th / float(max(1, h))

        pred_ball_theta: float | None = None
        if (
            self._last_ball_theta is not None
            and self._last_ball_t is not None
            and self._ball_omega_est is not None
            and (t - self._last_ball_t) < 0.45
        ):
            pred_ball_theta = wrap_angle(
                self._last_ball_theta + self._ball_omega_est * max(0.0, t - self._last_ball_t)
            )

        # 1. Advance Apple Vision zero-shot ball tracker if currently anchored
        ball_angle: float | None = None
        ball_r: float | None = None
        ball_conf = 0.0
        best_ball_xy: tuple[float, float] | None = None
        vision_ball_accepted = False
        box_sz = max(18.0, min(outer.rx, outer.ry) * 0.14)

        if self._vision_ball.active:
            vbox = self._vision_ball.update(image)
            if vbox is not None:
                self.last_inference_ms = vbox.latency_ms
                v_th, v_rn = outer.image_to_polar(vbox.cx, vbox.cy)
                gx = max(0, min(tw - 1, int(vbox.cx * sx_inv)))
                gy = max(0, min(th - 1, int(vbox.cy * sy_inv)))
                ry0, ry1 = max(0, gy - 4), min(th, gy + 5)
                rx0, rx1 = max(0, gx - 4), min(tw, gx + 5)
                sub_d = diff_pos[ry0:ry1, rx0:rx1]
                sub_l = luma[ry0:ry1, rx0:rx1]
                sub_s = sat[ry0:ry1, rx0:rx1]
                local_fg = (sub_d > 18.0) & (sub_l > 138.0) & (sub_s < 90.0)
                in_hud = safe_hud is not None and not bool(safe_hud[gy, gx])
                kin_ok = pred_ball_theta is None or abs(angle_diff(v_th, pred_ball_theta)) < 1.35
                # Snap to exact instantaneous sub-pixel foreground centroid inside Vision's gated ROI
                # (eliminates correlation-filter lag on fast-spinning balls while keeping Vision's anti-glare gate!)
                if 0.56 <= v_rn <= 1.16 and not in_hud and kin_ok and bool(np.any(local_fg)):
                    sub_w = sub_d[local_fg] * (sub_l[local_fg] / 255.0)
                    sub_px = px[ry0:ry1, rx0:rx1][local_fg]
                    sub_py = py[ry0:ry1, rx0:rx1][local_fg]
                    bx_ref = float(np.sum(sub_px * sub_w) / np.sum(sub_w))
                    by_ref = float(np.sum(sub_py * sub_w) / np.sum(sub_w))
                    ball_angle, ball_r = outer.image_to_polar(bx_ref, by_ref)
                    best_ball_xy = (round(bx_ref, 1), round(by_ref, 1))
                    ball_conf = min(1.0, max(0.50, vbox.confidence))
                    vision_ball_accepted = True
                else:
                    self._vision_ball.reset()

        if not vision_ball_accepted:
            ball_mask = (rn_o >= 0.60) & (rn_o <= 1.15) & (diff_pos > 22.0) & (luma > 145.0) & (sat < 85.0)
            if safe_hud is not None:
                ball_mask = ball_mask & safe_hud
            if bool(np.any(ball_mask)):
                ann_w = np.where((rn_o[ball_mask] >= 0.82) & (rn_o[ball_mask] <= 1.09), 1.35, 0.72)
                scores = (
                    diff_pos[ball_mask] * (luma[ball_mask] / 255.0) * ann_w * (1.0 - sat[ball_mask] / 180.0)
                )
                b_th = th_o[ball_mask]
                if pred_ball_theta is not None:
                    d_ang = np.abs(((b_th - pred_ball_theta + math.pi) % TWO_PI) - math.pi)
                    scores = scores * np.where(d_ang < 1.25, 1.4 - 0.25 * d_ang, 0.65)
                peak_i = int(np.argmax(scores))
                best_score = float(scores[peak_i])
                if best_score > 20.0:
                    bx_arr = px[ball_mask]
                    by_arr = py[ball_mask]
                    pkx, pky = float(bx_arr[peak_i]), float(by_arr[peak_i])
                    near = np.hypot(bx_arr - pkx, by_arr - pky) <= max(outer.rx, outer.ry) * 0.085
                    w_n = scores[near]
                    bx = float(np.sum(bx_arr[near] * w_n) / np.sum(w_n))
                    by = float(np.sum(by_arr[near] * w_n) / np.sum(w_n))
                    ball_angle, ball_r = outer.image_to_polar(bx, by)
                    best_ball_xy = (round(bx, 1), round(by, 1))
                    ball_conf = min(1.0, best_score / 95.0)
                    self._vision_ball.seed(image, bx, by, box_sz, box_sz)

        if ball_angle is not None:
            if self._last_ball_theta is not None and self._last_ball_t is not None:
                dt = t - self._last_ball_t
                if 0.005 < dt < 0.35:
                    inst = angle_diff(ball_angle, self._last_ball_theta) / dt
                    if abs(inst) < 30.0:
                        self._ball_omega_est = (
                            inst
                            if self._ball_omega_est is None
                            else 0.65 * self._ball_omega_est + 0.35 * inst
                        )
            self._last_ball_theta = ball_angle
            self._last_ball_t = t

        # 2. Rotor green `0` pocket via Apple Vision zero-shot tracker + green-excess verification
        g_ch = rgb[:, :, 1]
        g_excess = g_ch - np.maximum(rgb[:, :, 0], rgb[:, :, 2])
        rotor_angle: float | None = None
        rotor_conf = 0.0
        rotor_xy: tuple[float, float] | None = None
        vision_zero_ok = False
        z_sz = max(22.0, min(inner.rx, inner.ry) * 0.22)

        if self._vision_zero.active:
            zbox = self._vision_zero.update(image)
            if zbox is not None:
                z_th, z_rn = inner.image_to_polar(zbox.cx, zbox.cy)
                gx = max(0, min(tw - 1, int(zbox.cx * sx_inv)))
                gy = max(0, min(th - 1, int(zbox.cy * sy_inv)))
                ry0, ry1 = max(0, gy - 5), min(th, gy + 6)
                rx0, rx1 = max(0, gx - 5), min(tw, gx + 6)
                sub_g = g_excess[ry0:ry1, rx0:rx1]
                sub_gch = g_ch[ry0:ry1, rx0:rx1]
                sub_gm = (sub_gch > 68.0) & (sub_g > 20.0)
                if 0.50 <= z_rn <= 1.12 and bool(np.any(sub_gm)):
                    gw_s = sub_g[sub_gm] ** 2
                    w_s = float(np.sum(gw_s))
                    zx_ref = float(np.sum(px[ry0:ry1, rx0:rx1][sub_gm] * gw_s) / w_s)
                    zy_ref = float(np.sum(py[ry0:ry1, rx0:rx1][sub_gm] * gw_s) / w_s)
                    rotor_angle, _ = inner.image_to_polar(zx_ref, zy_ref)
                    rotor_conf = min(1.0, max(0.55, zbox.confidence))
                    rotor_xy = (round(zx_ref, 1), round(zy_ref, 1))
                    vision_zero_ok = True
                else:
                    self._vision_zero.reset()

        if not vision_zero_ok:
            green_mask = (rn_i >= 0.56) & (rn_i <= 1.06) & (g_ch > 70.0) & (g_excess > 22.0)
            if safe_hud is not None:
                green_mask = green_mask & safe_hud
            if bool(np.any(green_mask)):
                ge = g_excess[green_mask]
                gw = ge * ge
                w_sum = float(np.sum(gw))
                if w_sum > 0.0:
                    g_th = th_i[green_mask]
                    g_cos = float(np.sum(gw * np.cos(g_th)))
                    g_sin = float(np.sum(gw * np.sin(g_th)))
                    resultant = math.hypot(g_cos, g_sin) / w_sum
                    if resultant > 0.35:
                        rotor_angle = wrap_angle(math.atan2(g_sin, g_cos))
                        rotor_conf = min(1.0, resultant * min(1.0, float(np.max(ge)) / 60.0))
                        rx_c = float(np.sum(gw * px[green_mask]) / w_sum)
                        ry_c = float(np.sum(gw * py[green_mask]) / w_sum)
                        rotor_xy = (round(rx_c, 1), round(ry_c, 1))
                        self._vision_zero.seed(image, rx_c, ry_c, z_sz, z_sz)

        if rotor_angle is not None:
            if self._last_rotor_theta is not None and self._last_rotor_t is not None:
                dt = t - self._last_rotor_t
                if 0.005 < dt < 0.5:
                    inst_r = angle_diff(rotor_angle, self._last_rotor_theta) / dt
                    if abs(inst_r) < 10.0:
                        self._rotor_omega_est = (
                            inst_r
                            if self._rotor_omega_est is None
                            else 0.75 * self._rotor_omega_est + 0.25 * inst_r
                        )
            self._last_rotor_theta = rotor_angle
            self._last_rotor_t = t

        self._bg_luma = 0.92 * self._bg_luma + 0.08 * luma

        return FrameObservation(
            t=t,
            frame_index=frame_index,
            ball_angle=ball_angle,
            ball_radius_norm=ball_r,
            ball_confidence=round(ball_conf, 3),
            rotor_angle=rotor_angle,
            rotor_confidence=round(rotor_conf, 3),
            audio_rms=audio.rms if audio else 0.0,
            audio_hf_ratio=audio.hf_ratio if audio else 0.0,
            audio_impulse=audio.impulse if audio else 0.0,
            audio_cadence_hz=audio.cadence_hz if audio else 0.0,
            scene_cut=scene_cut,
            geom_confidence=self.geometry.confidence,
            ball_xy=best_ball_xy,
            rotor_zero_xy=rotor_xy,
            tracker_backend="vision_zero_shot",
        )

    def _observe_numpy(
        self,
        t: float,
        frame_index: int,
        w: int,
        h: int,
        tw: int,
        th: int,
        rgb: Any,
        scene_cut: bool,
        audio: AudioFrameFeatures | None,
    ) -> FrameObservation:
        np = _np
        red, green, blue = rgb.transpose(2, 0, 1)
        luma = 0.299 * red + 0.587 * green + 0.114 * blue

        if (
            self._bg_luma is None
            or self._bg_luma.shape != luma.shape
            or scene_cut
            or (self.motion and self.geometry.method == "centered_fallback")
        ):
            self._bg_luma = luma.copy()
            return FrameObservation(
                t=t,
                frame_index=frame_index,
                audio_rms=audio.rms if audio else 0.0,
                audio_hf_ratio=audio.hf_ratio if audio else 0.0,
                audio_impulse=audio.impulse if audio else 0.0,
                audio_cadence_hz=audio.cadence_hz if audio else 0.0,
                scene_cut=scene_cut,
                geom_confidence=self.geometry.confidence,
            )

        px, py, rn_o, th_o, rn_i, th_i = self._ensure_polar_grids(w, h, tw, th)
        diff_pos = luma - self._bg_luma
        rb_max = np.maximum(red, blue)
        sat = np.maximum(rb_max, green) - np.minimum(np.minimum(red, blue), green)

        # Causal motion prediction prior for ball gating
        pred_ball_theta: float | None = None
        if (
            self._last_ball_theta is not None
            and self._last_ball_t is not None
            and self._ball_omega_est is not None
            and (t - self._last_ball_t) < 0.45
        ):
            pred_ball_theta = wrap_angle(
                self._last_ball_theta + self._ball_omega_est * max(0.0, t - self._last_ball_t)
            )

        # 1. Ball detection: prioritize outer track annulus outside inner rotor, masking YouTube captions/HUD
        if self.motion:
            # 只在数字环外找相对背景变亮的球，避开旋转的金属格栅和固定反光。
            track = (rn_i > 1.09) & (rn_o < 1.26)
            ball_mask = track & (diff_pos > 19) & (luma > 38) & (sat < 110)
            if np.count_nonzero(ball_mask) > 0.022 * np.count_nonzero(track):
                ball_mask = _isolated_track_ball(
                    ball_mask,
                    luma,
                    sat,
                    red - green,
                    rn_o,
                    th_o,
                    self.geometry.inner_rotor,
                    tw / w,
                )
        else:
            safe_hud = compute_caption_hud_exclusion_mask(rgb, luma)
            ball_mask = (rn_o >= 0.60) & (rn_o <= 1.15) & (diff_pos > 22.0) & (luma > 145.0) & (sat < 85.0)
            if safe_hud is not None:
                ball_mask &= safe_hud
        ball_angle: float | None = None
        ball_r: float | None = None
        ball_conf = 0.0
        best_ball_xy: tuple[float, float] | None = None

        if bool(np.any(ball_mask)):
            ann_w = np.where((rn_o[ball_mask] >= 0.82) & (rn_o[ball_mask] <= 1.09), 1.35, 0.72)
            if self.motion:
                scores = diff_pos[ball_mask] * ann_w
            else:
                scores = (
                    diff_pos[ball_mask] * (luma[ball_mask] / 255.0) * ann_w * (1.0 - sat[ball_mask] / 180.0)
                )
            b_th = th_o[ball_mask]
            if pred_ball_theta is not None:
                d_ang = np.abs(((b_th - pred_ball_theta + math.pi) % TWO_PI) - math.pi)
                scores = scores * np.where(d_ang < 1.25, 1.4 - 0.25 * d_ang, 0.65)
            peak_i = int(np.argmax(scores))
            best_score = float(scores[peak_i])
            if best_score > 20.0 and (not self.motion or len(scores) >= 3):
                bx_arr = px[ball_mask]
                by_arr = py[ball_mask]
                pkx, pky = float(bx_arr[peak_i]), float(by_arr[peak_i])
                outer = self.geometry.outer_track
                near = np.hypot(bx_arr - pkx, by_arr - pky) <= max(outer.rx, outer.ry) * 0.085
                w_n = scores[near]
                bx = float(np.sum(bx_arr[near] * w_n) / np.sum(w_n))
                by = float(np.sum(by_arr[near] * w_n) / np.sum(w_n))
                ball_angle, ball_r = outer.image_to_polar(bx, by)
                best_ball_xy = (round(bx, 1), round(by, 1))
                ball_conf = min(1.0, best_score / 95.0)
                if self._last_ball_theta is not None and self._last_ball_t is not None:
                    dt = t - self._last_ball_t
                    if 0.005 < dt < 0.35:
                        inst = angle_diff(ball_angle, self._last_ball_theta) / dt
                        if abs(inst) < 30.0:
                            self._ball_omega_est = (
                                inst
                                if self._ball_omega_est is None
                                else 0.65 * self._ball_omega_est + 0.35 * inst
                            )
                self._last_ball_theta = ball_angle
                self._last_ball_t = t

        # 2. Rotor green `0` pocket detection on the calibrated inner rotor ring
        g_excess = green - rb_max
        wheel_pockets = 0
        if self.motion:
            ring = (rn_i >= 0.65) & (rn_i <= 1.05)
            selected, layout = _zero_sector(rgb[ring], th_i[ring])
            if self._wheel_pockets == 37:
                if layout == 38:
                    self._double_votes += 1
                    self._single_votes = 0
                    if self._double_votes >= 5:
                        self._wheel_pockets = 38
                elif layout == 37:
                    self._double_votes = 0
            else:
                if layout == 38:
                    self._single_votes = 0
                elif layout == 37:
                    self._single_votes += 1
                    if self._single_votes >= 8:
                        self._wheel_pockets = 37
                        self._double_votes = 0
                        self._single_votes = 0
            # 连续确认双零后，短暂单见 00 不回退；持续稳定单零帧则允许从误判恢复。
            wheel_pockets = self._wheel_pockets
            green_mask = np.zeros_like(ring)
            if layout == wheel_pockets:
                green_mask[ring] = selected
        else:
            green_mask = (rn_i >= 0.56) & (rn_i <= 1.06) & (green > 72.0) & (g_excess > 24.0)
        rotor_angle: float | None = None
        rotor_conf = 0.0
        rotor_xy: tuple[float, float] | None = None

        if bool(np.any(green_mask)):
            ge = g_excess[green_mask]
            gw = ge * ge
            w_sum = float(np.sum(gw))
            if w_sum > 0.0:
                g_th = th_i[green_mask]
                g_cos = float(np.sum(gw * np.cos(g_th)))
                g_sin = float(np.sum(gw * np.sin(g_th)))
                resultant = math.hypot(g_cos, g_sin) / w_sum
                if resultant > (0.80 if self.motion else 0.35):
                    rotor_angle = wrap_angle(math.atan2(g_sin, g_cos))
                    rotor_conf = min(
                        1.0, resultant * min(1.0, float(np.max(ge)) / (14.0 if self.motion else 60.0))
                    )
                    rx_c = float(np.sum(gw * px[green_mask]) / w_sum)
                    ry_c = float(np.sum(gw * py[green_mask]) / w_sum)
                    rotor_xy = (round(rx_c, 1), round(ry_c, 1))
                    if self._last_rotor_theta is not None and self._last_rotor_t is not None:
                        dt = t - self._last_rotor_t
                        if 0.005 < dt < 0.5:
                            inst_r = angle_diff(rotor_angle, self._last_rotor_theta) / dt
                            if abs(inst_r) < 10.0:
                                self._rotor_omega_est = (
                                    inst_r
                                    if self._rotor_omega_est is None
                                    else 0.75 * self._rotor_omega_est + 0.25 * inst_r
                                )
                    self._last_rotor_theta = rotor_angle
                    self._last_rotor_t = t

        # Causal background EMA update
        self._bg_luma = 0.92 * self._bg_luma + 0.08 * luma

        return FrameObservation(
            t=t,
            frame_index=frame_index,
            ball_angle=ball_angle,
            ball_radius_norm=ball_r,
            ball_confidence=round(ball_conf, 3),
            rotor_angle=rotor_angle,
            rotor_confidence=round(rotor_conf, 3),
            audio_rms=audio.rms if audio else 0.0,
            audio_hf_ratio=audio.hf_ratio if audio else 0.0,
            audio_impulse=audio.impulse if audio else 0.0,
            audio_cadence_hz=audio.cadence_hz if audio else 0.0,
            scene_cut=scene_cut,
            geom_confidence=self.geometry.confidence,
            tracker_backend="motion" if self.motion else "classic",
            wheel_pockets=wheel_pockets,
            ball_xy=best_ball_xy,
            rotor_zero_xy=rotor_xy,
        )

    def _observe_pure_python(
        self,
        t: float,
        frame_index: int,
        w: int,
        h: int,
        tw: int,
        th: int,
        rgb: bytes,
        scene_cut: bool,
        audio: AudioFrameFeatures | None,
    ) -> FrameObservation:
        sx = w / float(tw)
        sy = h / float(th)
        n_pix = tw * th
        luma = [0.299 * rgb[p * 3] + 0.587 * rgb[p * 3 + 1] + 0.114 * rgb[p * 3 + 2] for p in range(n_pix)]
        if self._bg_luma is None or len(self._bg_luma) != n_pix or scene_cut:
            self._bg_luma = luma
            return FrameObservation(t=t, frame_index=frame_index, scene_cut=scene_cut)

        bg = self._bg_luma
        outer = self.geometry.outer_track
        inner = self.geometry.inner_rotor
        best_ball = (0.0, 0.0, 0.0)
        g_w = g_cos = g_sin = gx = gy = 0.0

        for p in range(n_pix):
            y, x = divmod(p, tw)
            px, py = (x + 0.5) * sx, (y + 0.5) * sy
            i = p * 3
            r_c, g_c, b_c = rgb[i], rgb[i + 1], rgb[i + 2]
            diff = luma[p] - bg[p]
            _, rn_o = outer.image_to_polar(px, py)
            if 0.62 <= rn_o <= 1.14 and diff > 22.0 and luma[p] > 145.0:
                sat = max(r_c, g_c, b_c) - min(r_c, g_c, b_c)
                if sat < 85:
                    sc = diff * (luma[p] / 255.0)
                    if sc > best_ball[0]:
                        best_ball = (sc, px, py)
            th_i, rn_i = inner.image_to_polar(px, py)
            if 0.56 <= rn_i <= 1.06 and g_c > 72 and (g_c - max(r_c, b_c)) > 24:
                ge = float(g_c - max(r_c, b_c)) ** 2
                g_w += ge
                g_cos += ge * math.cos(th_i)
                g_sin += ge * math.sin(th_i)
                gx += ge * px
                gy += ge * py
            bg[p] = 0.92 * bg[p] + 0.08 * luma[p]

        ball_ang, ball_r = (
            outer.image_to_polar(best_ball[1], best_ball[2]) if best_ball[0] > 20 else (None, None)
        )
        rot_ang = wrap_angle(math.atan2(g_sin, g_cos)) if g_w > 0 else None
        return FrameObservation(
            t=t,
            frame_index=frame_index,
            ball_angle=ball_ang,
            ball_radius_norm=ball_r,
            ball_confidence=min(1.0, best_ball[0] / 95.0) if best_ball[0] > 20 else 0.0,
            rotor_angle=rot_ang,
            rotor_confidence=0.8 if rot_ang is not None else 0.0,
            audio_rms=audio.rms if audio else 0.0,
            audio_hf_ratio=audio.hf_ratio if audio else 0.0,
            audio_impulse=audio.impulse if audio else 0.0,
            audio_cadence_hz=audio.cadence_hz if audio else 0.0,
            scene_cut=scene_cut,
            geom_confidence=self.geometry.confidence,
            ball_xy=(round(best_ball[1], 1), round(best_ball[2], 1)) if best_ball[0] > 20 else None,
            rotor_zero_xy=(round(gx / g_w, 1), round(gy / g_w, 1)) if g_w > 0 else None,
        )
