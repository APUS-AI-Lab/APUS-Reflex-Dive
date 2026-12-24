#!/usr/bin/env python3
"""Build a visually-audited, strictly zero-leakage 2-class (`ball`, `zero_pocket`) YOLOv8n dataset.

Classes:
  0: ball
  1: zero_pocket

Strict Zero-Leakage Split:
  TRAIN real wheels ONLY:
    - mpcodingdev_19_result_12.mp4  (88° overhead auto-roulette)
    - cbaezp_roulette_test.mp4      (90° 4K dark-track overhead)
    - philipperemy_bordeaux_{01,02,03,04} (45° 60fps real casino)
  STRICT ZERO-SHOT HOLDOUT (NEVER touched here!):
    - philipperemy_wheelA_1_1.mov
    - anazeus1_evolution_auto_oblique60.mp4
    - wechat_demo.mp4
    - philipperemy_bordeaux_18.mp4

Produces:
  - /tmp/roulette-yolo-dataset/{images,labels}/{train,val}/
  - /tmp/roulette-yolo-dataset/data.yaml
  - /tmp/roulette-yolo-dataset/audit_*.jpg  (visual verification contact sheets!)
"""

from __future__ import annotations

import math
import random
import shutil
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from reflexdive.sim.roulette import EUROPEAN_WHEEL, POCKET_RAD, pocket_color  # noqa: E402
from reflexdive.sim.view_normalizer import (  # noqa: E402
    TWO_PI,
    EllipseModel,
    angle_diff,
    fit_ellipse_from_rim_points,
    wrap_angle,
)


def _read_video_cv2(path: Path, *, target_fps: float = 15.0, max_edge: int = 720, max_frames: int = 360):
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise RuntimeError(f"cv2 failed to open {path}")
    src_fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
    if src_fps <= 0 or src_fps > 240:
        src_fps = 30.0
    step = max(1, int(round(src_fps / max(1.0, target_fps))))
    frames_rgb: list[np.ndarray] = []
    times: list[float] = []
    idx = 0
    while len(frames_rgb) < max_frames:
        ok, bgr = cap.read()
        if not ok:
            break
        if idx % step == 0:
            h, w = bgr.shape[:2]
            if max(w, h) > max_edge:
                sc = max_edge / float(max(w, h))
                bgr = cv2.resize(
                    bgr, (max(2, int(w * sc)), max(2, int(h * sc))), interpolation=cv2.INTER_AREA
                )
            frames_rgb.append(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
            times.append(idx / src_fps)
        idx += 1
    cap.release()
    return frames_rgb, times


REAL_DIR = Path("/tmp/roulette-real-videos")
OUT_DIR = Path("/tmp/roulette-yolo-dataset")
CBAEZP_WEIGHTS = Path("/tmp/roulette-open-assets/cbaezp_last.pt")

TRAIN_REAL_VIDEOS = [
    ("mpcodingdev", REAL_DIR / "mpcodingdev_19_result_12.mp4", 18.0),
    ("cbaezp", REAL_DIR / "cbaezp_roulette_test.mp4", 12.0),
    ("bordeaux01", REAL_DIR / "philipperemy_bordeaux_oblique45_audio.mp4", 15.0),
    ("bordeaux02", REAL_DIR / "philipperemy_bordeaux_02.mp4", 15.0),
    ("bordeaux03", REAL_DIR / "philipperemy_bordeaux_03.mp4", 12.0),
    ("bordeaux04", REAL_DIR / "philipperemy_bordeaux_04.mp4", 12.0),
]


def _ransac_constant_omega(times: list[float], angles: list[float], inlier_rad: float = 0.16):
    """Fit `theta(t) = theta0 + omega * t (mod 2pi)` robustly via pairwise RANSAC."""
    n = len(times)
    if n < 6:
        return None
    best_inliers: list[int] = []
    best_model = (0.0, 0.0)
    rng = random.Random(42)
    t_arr = np.array(times, dtype=np.float64)
    a_arr = np.array(angles, dtype=np.float64)

    for _ in range(900):
        i = rng.randrange(n)
        j = rng.randrange(n)
        dt = t_arr[j] - t_arr[i]
        if abs(dt) < 0.25 or abs(dt) > 3.5:
            continue
        # Test wrap k in {-2, -1, 0, 1, 2}
        base_da = angle_diff(float(a_arr[j]), float(a_arr[i]))
        for k in (-1, 0, 1):
            omega = (base_da + k * TWO_PI) / dt
            if not (0.25 <= abs(omega) <= 5.0):
                continue
            th0 = wrap_angle(float(a_arr[i]) - omega * float(t_arr[i]))
            pred = np.mod(th0 + omega * t_arr, TWO_PI)
            err = np.abs(np.mod(a_arr - pred + math.pi, TWO_PI) - math.pi)
            inliers = np.where(err < inlier_rad)[0]
            if len(inliers) > len(best_inliers):
                best_inliers = inliers.tolist()
                best_model = (th0, omega)

    if len(best_inliers) < max(8, int(n * 0.25)):
        return None

    # Unwrap inliers relative to RANSAC model and do least squares refit
    th0, omega = best_model
    ts_in = t_arr[best_inliers]
    pred_in = th0 + omega * ts_in
    da_in = np.mod(a_arr[best_inliers] - np.mod(pred_in, TWO_PI) + math.pi, TWO_PI) - math.pi
    unwrapped = pred_in + da_in
    # Linear regression
    tm = float(np.mean(ts_in))
    am = float(np.mean(unwrapped))
    sxx = float(np.sum((ts_in - tm) ** 2))
    if sxx < 1e-6:
        return None
    omega_f = float(np.sum((ts_in - tm) * (unwrapped - am)) / sxx)
    th0_f = wrap_angle(am - omega_f * tm)
    return th0_f, omega_f, best_inliers


def _extract_zero_orbit_and_model(frames_rgb: list[np.ndarray], times: list[float], tag: str):
    """Offline constant-velocity RANSAC for exact green `0` pocket trajectory & ellipse."""
    h, w, _ = frames_rgb[0].shape
    n = len(frames_rgb)
    # Use full-video pixel temporal std to isolate moving rotor area
    sample_idx = np.linspace(0, n - 1, min(40, n), dtype=int)
    stack = np.stack([frames_rgb[i].astype(np.float32) for i in sample_idx], axis=0)
    tstd = np.mean(np.std(stack, axis=0), axis=2)
    moving_mask = tstd > np.percentile(tstd, 65)

    # Detect candidate green `0` centroid on every frame using normalized green excess
    cand_t: list[float] = []
    cand_xy: list[tuple[float, float]] = []
    for k in range(n):
        rgb = frames_rgb[k].astype(np.float32)
        r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
        g_ex = (g - np.maximum(r, b)) / (r + g + b + 35.0)
        # Keep only pixels in moving rotor region with positive green excess
        g_thr = 0.055 if tag == "cbaezp" else 0.085
        g_min = 32.0 if tag == "cbaezp" else 55.0
        mask = moving_mask & (g > g_min) & (g_ex > g_thr)
        if int(np.sum(mask)) < 8:
            continue
        # Connected component with strongest integrated green score (avoids scattered noise)
        mask_u8 = mask.astype(np.uint8)
        num_cc, labels, stats, centroids = cv2.connectedComponentsWithStats(mask_u8, connectivity=8)
        best_sc = 0.0
        best_pt = None
        for cid in range(1, num_cc):
            area = int(stats[cid, cv2.CC_STAT_AREA])
            if area < 8 or area > (w * h * 0.04):
                continue
            sc = float(np.sum(g_ex[labels == cid] ** 2))
            if sc > best_sc:
                best_sc = sc
                best_pt = (float(centroids[cid, 0]), float(centroids[cid, 1]))
        if best_pt is not None:
            cand_t.append(times[k])
            cand_xy.append(best_pt)

    if len(cand_xy) < 12:
        return None, None, None

    # Fit ellipse to green-pocket orbit points with iterative 2-pass outlier trimming
    pts = list(cand_xy)
    el: EllipseModel | None = None
    for _ in range(3):
        if len(pts) < 10:
            return None, None, None
        el = fit_ellipse_from_rim_points(pts)
        rads = [el.image_to_polar(x, y)[1] for x, y in pts]
        med_r = float(np.median(rads))
        pts = [p for p, r_v in zip(pts, rads) if abs(r_v - med_r) < 0.22]

    assert el is not None
    angs = [el.image_to_polar(x, y)[0] for x, y in cand_xy]
    fit = _ransac_constant_omega(cand_t, angs, inlier_rad=0.18)
    if fit is None:
        return None, None, None
    th0, omega_r, inlier_idxs = fit
    # Refit ellipse strictly on RANSAC inliers for sub-pixel accuracy!
    inlier_pts = [cand_xy[i] for i in inlier_idxs]
    el = fit_ellipse_from_rim_points(inlier_pts)
    inlier_angs = [el.image_to_polar(x, y)[0] for x, y in inlier_pts]
    inlier_ts = [cand_t[i] for i in inlier_idxs]
    fit2 = _ransac_constant_omega(inlier_ts, inlier_angs, inlier_rad=0.14)
    if fit2 is not None:
        th0, omega_r, _ = fit2

    # Estimate perspective-correct pocket box size from ellipse radii
    # One pocket is 2*pi/37 rad wide tangentially and ~0.18*r radially
    zero_boxes: dict[int, tuple[float, float, float, float]] = {}
    for k, t_k in enumerate(times):
        ang = wrap_angle(th0 + omega_r * t_k)
        zx, zy = el.polar_to_image(ang, 1.0)
        if not (4 <= zx <= w - 4 and 4 <= zy <= h - 4):
            continue
        # Local tangent & radial pixel span
        p_t1 = el.polar_to_image(ang + POCKET_RAD * 0.65, 1.0)
        p_t2 = el.polar_to_image(ang - POCKET_RAD * 0.65, 1.0)
        p_r1 = el.polar_to_image(ang, 0.84)
        p_r2 = el.polar_to_image(ang, 1.16)
        bw = max(16.0, abs(p_t1[0] - p_t2[0]), abs(p_r1[0] - p_r2[0])) * 1.18
        bh = max(16.0, abs(p_t1[1] - p_t2[1]), abs(p_r1[1] - p_r2[1])) * 1.18
        zero_boxes[k] = (zx, zy, bw, bh)

    return el, (th0, omega_r), zero_boxes


def _extract_ball_boxes_offline(
    frames_rgb: list[np.ndarray],
    times: list[float],
    zero_el: EllipseModel,
    tag: str,
    cbaezp_model=None,
) -> dict[int, tuple[float, float, float, float]]:
    """High-precision offline ball labeling using median background + trajectory continuity."""
    h, w, _ = frames_rgb[0].shape
    n = len(frames_rgb)
    sample_idx = np.linspace(0, n - 1, min(60, n), dtype=int)
    med_rgb = np.median(np.stack([frames_rgb[i] for i in sample_idx], axis=0), axis=0).astype(np.float32)
    med_luma = 0.299 * med_rgb[:, :, 0] + 0.587 * med_rgb[:, :, 1] + 0.114 * med_rgb[:, :, 2]

    # Case 1: cbaezp video has an MIT pretrained YOLOv8n specifically trained on this exact video
    if tag == "cbaezp" and cbaezp_model is not None:
        raw: list[tuple[int, float, float, float, float, float]] = []
        for k, rgb in enumerate(frames_rgb):
            bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            res = cbaezp_model.predict(bgr, conf=0.35, imgsz=640, verbose=False)[0]
            if res.boxes is None or len(res.boxes) == 0:
                continue
            best_i = int(res.boxes.conf.argmax().item())
            conf = float(res.boxes.conf[best_i].item())
            x1, y1, x2, y2 = [float(v) for v in res.boxes.xyxy[best_i].tolist()]
            cx, cy = 0.5 * (x1 + x2), 0.5 * (y1 + y2)
            bw, bh = max(14.0, (x2 - x1) * 1.15), max(14.0, (y2 - y1) * 1.15)
            # Verify real temporal contrast against median background OR high conf (>0.75)
            ix0, iy0 = max(0, int(x1)), max(0, int(y1))
            ix1, iy1 = min(w, int(x2) + 1), min(h, int(y2) + 1)
            diff_max = float(
                np.max(np.abs(rgb[iy0:iy1, ix0:ix1].astype(np.float32) - med_rgb[iy0:iy1, ix0:ix1]))
            )
            if conf >= 0.72 or diff_max > 18.0:
                raw.append((k, cx, cy, bw, bh, conf))
        # Reject isolated single-frame jumps (>90px from both neighbors)
        out: dict[int, tuple[float, float, float, float]] = {}
        for i, (k, cx, cy, bw, bh, conf) in enumerate(raw):
            ok_prev = (
                i > 0
                and (raw[i][0] - raw[i - 1][0] <= 3)
                and math.hypot(cx - raw[i - 1][1], cy - raw[i - 1][2]) < 110
            )
            ok_next = (
                i + 1 < len(raw)
                and (raw[i + 1][0] - raw[i][0] <= 3)
                and math.hypot(cx - raw[i + 1][1], cy - raw[i + 1][2]) < 110
            )
            if ok_prev or ok_next or conf >= 0.80:
                out[k] = (cx, cy, bw, bh)
        return out

    # Case 2: mpcodingdev & bordeaux — offline median background strictly outside inner metallic frets!
    yy, xx = np.mgrid[0:h, 0:w]
    c = math.cos(zero_el.rot_rad)
    s = math.sin(zero_el.rot_rad)
    u = ((xx - zero_el.cx) * c + (yy - zero_el.cy) * s) / max(1.0, zero_el.rx)
    v = (-(xx - zero_el.cx) * s + (yy - zero_el.cy) * c) / max(1.0, zero_el.ry)
    r_zero = np.hypot(u, v)

    # Outer wooden track lies outside the pocket ring (`r_zero` = pocket center ring ~ 0.85 of rotor outer rim)
    if tag == "mpcodingdev":
        outer_ring = (r_zero >= 1.18) & (r_zero <= 1.75)
        full_ring = (r_zero >= 0.72) & (r_zero <= 1.75)
        ball_sz = max(18.0, min(zero_el.rx, zero_el.ry) * 0.14)
    else:
        # Bordeaux 45° oblique: outer wooden track is shifted slightly up (height parallax) & outside frets
        u_sh = ((xx - zero_el.cx) * c + (yy - (zero_el.cy - zero_el.ry * 0.08)) * s) / max(1.0, zero_el.rx)
        v_sh = (-(xx - zero_el.cx) * s + (yy - (zero_el.cy - zero_el.ry * 0.08)) * c) / max(1.0, zero_el.ry)
        r_sh = np.hypot(u_sh, v_sh)
        outer_ring = (r_sh >= 1.24) & (r_sh <= 1.88)
        full_ring = (r_sh >= 0.75) & (r_sh <= 1.88)
        ball_sz = max(18.0, min(zero_el.rx, zero_el.ry) * 0.16)

    # Pass 1: Extract high-SNR ball centroids on the clean outer wooden track (zero chrome frets!)
    outer_pts: dict[int, tuple[float, float, float]] = {}
    for k, rgb in enumerate(frames_rgb):
        f = rgb.astype(np.float32)
        luma = 0.299 * f[:, :, 0] + 0.587 * f[:, :, 1] + 0.114 * f[:, :, 2]
        sat = np.max(f, axis=2) - np.min(f, axis=2)
        diff = luma - med_luma
        mask = outer_ring & (diff > 28.0) & (luma > 140.0) & (sat < 85.0)
        if int(np.sum(mask)) < 4:
            continue
        num_cc, labels, stats, centroids = cv2.connectedComponentsWithStats(
            mask.astype(np.uint8), connectivity=8
        )
        best = None
        for cid in range(1, num_cc):
            area = int(stats[cid, cv2.CC_STAT_AREA])
            bw_c = int(stats[cid, cv2.CC_STAT_WIDTH])
            bh_c = int(stats[cid, cv2.CC_STAT_HEIGHT])
            if area < 4 or area > 900 or max(bw_c, bh_c) > 55:
                continue
            sc = float(np.sum(diff[labels == cid] * (luma[labels == cid] / 255.0)))
            if best is None or sc > best[0]:
                best = (sc, float(centroids[cid, 0]), float(centroids[cid, 1]))
        if best is not None and best[0] > 180.0:
            outer_pts[k] = (best[1], best[2], best[0])

    # Pass 2: Enforce smooth temporal trajectory (kills any isolated glare/hand flash!)
    keys = sorted(outer_pts.keys())
    clean: dict[int, tuple[float, float, float, float]] = {}
    if len(keys) < 10:
        return clean

    # Fit outer ball ellipse from clean outer track points to reject non-track detections!
    raw_xy = [(outer_pts[k][0], outer_pts[k][1]) for k in keys]
    track_el = fit_ellipse_from_rim_points(raw_xy)
    # Trim outliers > 0.18 away from fitted track ellipse
    inlier_keys = [
        k for k in keys if abs(track_el.image_to_polar(outer_pts[k][0], outer_pts[k][1])[1] - 1.0) < 0.16
    ]
    if len(inlier_keys) >= 10:
        track_el = fit_ellipse_from_rim_points([(outer_pts[k][0], outer_pts[k][1]) for k in inlier_keys])

    # Keep only temporally coherent points along the track
    filtered_keys: list[int] = []
    for i, k in enumerate(inlier_keys):
        cx, cy, _ = outer_pts[k]
        ang = track_el.image_to_polar(cx, cy)[0]
        ok = False
        for nb_i in (i - 1, i + 1):
            if 0 <= nb_i < len(inlier_keys):
                kn = inlier_keys[nb_i]
                dt = abs(times[k] - times[kn])
                if 0.005 < dt < 0.25:
                    ang_n = track_el.image_to_polar(outer_pts[kn][0], outer_pts[kn][1])[0]
                    if abs(angle_diff(ang, ang_n)) / dt < 24.0:
                        ok = True
                        break
        if ok:
            filtered_keys.append(k)
            clean[k] = (cx, cy, ball_sz, ball_sz)

    # Pass 3: Gently extend forward into the inward drop/settle phase via tight local gating (<42px)
    if filtered_keys:
        last_k = filtered_keys[-1]
        lx, ly = outer_pts[last_k][0], outer_pts[last_k][1]
        misses = 0
        for k in range(last_k + 1, n):
            f = frames_rgb[k].astype(np.float32)
            luma = 0.299 * f[:, :, 0] + 0.587 * f[:, :, 1] + 0.114 * f[:, :, 2]
            sat = np.max(f, axis=2) - np.min(f, axis=2)
            diff = luma - med_luma
            # Local search disk around last known position
            gate = ((xx - lx) ** 2 + (yy - ly) ** 2) <= (42.0**2)
            mask = full_ring & gate & (diff > 26.0) & (luma > 145.0) & (sat < 80.0)
            if int(np.sum(mask)) >= 5:
                ys_m, xs_m = np.nonzero(mask)
                w_m = diff[mask] * (luma[mask] / 255.0)
                nx = float(np.sum(xs_m * w_m) / np.sum(w_m))
                ny = float(np.sum(ys_m * w_m) / np.sum(w_m))
                if math.hypot(nx - lx, ny - ly) < 38.0:
                    clean[k] = (nx, ny, ball_sz, ball_sz)
                    lx, ly = nx, ny
                    misses = 0
                    continue
            misses += 1
            if misses >= 5:
                break

    return clean


def _save_yolo_sample(
    img_rgb: np.ndarray,
    boxes: list[tuple[int, float, float, float, float]],  # (cls, cx, cy, bw, bh) in pixels
    stem: str,
    split: str,
) -> None:
    h, w, _ = img_rgb.shape
    img_path = OUT_DIR / "images" / split / f"{stem}.jpg"
    lbl_path = OUT_DIR / "labels" / split / f"{stem}.txt"
    cv2.imwrite(str(img_path), cv2.cvtColor(img_rgb, cv2.COLOR_RGB2BGR), [int(cv2.IMWRITE_JPEG_QUALITY), 92])
    lines = []
    for cls, cx, cy, bw, bh in boxes:
        x1 = max(0.0, cx - 0.5 * bw)
        y1 = max(0.0, cy - 0.5 * bh)
        x2 = min(float(w), cx + 0.5 * bw)
        y2 = min(float(h), cy + 0.5 * bh)
        nw = (x2 - x1) / float(w)
        nh = (y2 - y1) / float(h)
        if nw < 0.008 or nh < 0.008:
            continue
        ncx = (0.5 * (x1 + x2)) / float(w)
        ncy = (0.5 * (y1 + y2)) / float(h)
        lines.append(f"{cls} {ncx:.6f} {ncy:.6f} {nw:.6f} {nh:.6f}")
    lbl_path.write_text("\n".join(lines) + ("\n" if lines else ""))


def _apply_photometric_jitter(img: np.ndarray, rng: random.Random) -> np.ndarray:
    """Apply realistic casino lighting / white-balance / neon / exposure jitter."""
    out = img.astype(np.float32)
    # Random per-channel gain (warm tungsten, cool LED, slight pink/cyan casino tint)
    gains = np.array(
        [rng.uniform(0.78, 1.24), rng.uniform(0.82, 1.20), rng.uniform(0.78, 1.26)], dtype=np.float32
    )
    out = out * gains[None, None, :]
    # Exposure / contrast shift
    alpha = rng.uniform(0.72, 1.32)
    beta = rng.uniform(-22.0, 22.0)
    out = out * alpha + beta
    if rng.random() < 0.25:
        # Subtle Gaussian sensor noise
        noise = np.random.default_rng(rng.randrange(10**9)).normal(0.0, rng.uniform(2.0, 7.0), out.shape)
        out = out + noise
    return np.clip(out, 0, 255).astype(np.uint8)


def _crop_and_remap(
    img: np.ndarray,
    boxes: list[tuple[int, float, float, float, float]],
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    out_size: int = 512,
):
    crop = img[y0:y1, x0:x1]
    ch, cw = crop.shape[:2]
    scale = float(out_size) / float(max(1, max(cw, ch)))
    rw, rh = max(1, int(round(cw * scale))), max(1, int(round(ch * scale)))
    resized = cv2.resize(crop, (rw, rh), interpolation=cv2.INTER_LINEAR)
    pad_x = (out_size - rw) // 2
    pad_y = (out_size - rh) // 2
    canvas = np.full((out_size, out_size, 3), 114, dtype=np.uint8)
    canvas[pad_y : pad_y + rh, pad_x : pad_x + rw] = resized
    new_boxes = []
    for cls, cx, cy, bw, bh in boxes:
        if not (x0 - 2 <= cx <= x1 + 2 and y0 - 2 <= cy <= y1 + 2):
            continue
        ncx = (cx - x0) * scale + pad_x
        ncy = (cy - y0) * scale + pad_y
        nbw = bw * scale
        nbh = bh * scale
        if 2 <= ncx <= out_size - 2 and 2 <= ncy <= out_size - 2:
            new_boxes.append((cls, ncx, ncy, nbw, nbh))
    return canvas, new_boxes


def _embed_in_browser_canvas(
    img: np.ndarray,
    boxes: list[tuple[int, float, float, float, float]],
    rng: random.Random,
    out_size: int = 512,
):
    """Embed wheel inside a dark browser / live-casino UI canvas with hard-negative green '0' betting felt!"""
    canvas = np.full(
        (out_size, out_size, 3),
        (rng.randint(10, 28), rng.randint(14, 34), rng.randint(20, 44)),
        dtype=np.uint8,
    )
    # Draw fake bottom betting grid (including a GREEN '0' cell as hard negative!)
    if rng.random() < 0.75:
        gy0 = int(out_size * rng.uniform(0.66, 0.76))
        cv2.rectangle(canvas, (18, gy0), (out_size - 18, out_size - 14), (16, 42, 30), -1)
        # Hard-negative green "0" betting button!
        cv2.rectangle(canvas, (22, gy0 + 4), (58, out_size - 18), (20, 145, 58), -1)
        cv2.putText(canvas, "0", (31, gy0 + 48), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (240, 240, 240), 2)
        for col in range(12):
            rx0 = 62 + col * 34
            for row in range(3):
                ry0 = gy0 + 4 + row * 28
                c_cell = (165, 28, 32) if (col + row) % 2 == 0 else (24, 28, 36)
                cv2.rectangle(canvas, (rx0, ry0), (rx0 + 31, ry0 + 25), c_cell, -1)
    # Draw fake sidebar scoreboard
    if rng.random() < 0.6:
        sx0 = 8 if rng.random() < 0.5 else out_size - 92
        cv2.rectangle(canvas, (sx0, 24), (sx0 + 84, out_size - 130), (14, 22, 34), -1)
        for k in range(6):
            cc = (22, 165, 65) if k == 2 else ((185, 35, 35) if k % 2 == 0 else (35, 40, 48))
            cv2.circle(canvas, (sx0 + 24, 48 + k * 34), 10, cc, -1)
            cv2.circle(canvas, (sx0 + 58, 48 + k * 34), 6, (235, 235, 240), -1)  # hard-neg white dot!

    # Resize wheel image into a smaller sub-window (32% - 68% of canvas)
    frac = rng.uniform(0.36, 0.68)
    ih, iw = img.shape[:2]
    scale = (out_size * frac) / float(max(iw, ih))
    rw, rh = max(48, int(round(iw * scale))), max(48, int(round(ih * scale)))
    small = cv2.resize(img, (rw, rh), interpolation=cv2.INTER_AREA)
    ox = rng.randint(10, max(10, out_size - rw - 10))
    oy = rng.randint(10, max(10, int(out_size * 0.65) - rh))
    canvas[oy : oy + rh, ox : ox + rw] = small
    new_boxes = [
        (cls, cx * scale + ox, cy * scale + oy, bw * scale, bh * scale) for cls, cx, cy, bw, bh in boxes
    ]
    return canvas, new_boxes


def _render_photorealistic_synthetic(
    rng: random.Random,
    real_ball_patches: list[np.ndarray],
    real_zero_patches: list[np.ndarray],
    size: int = 512,
):
    """Render a richly domain-randomized physical European wheel (20°-90°, diverse wood/turret/glare/blur)."""
    # Random wood / table / casino palette
    bg_palettes = [(16, 20, 26), (22, 46, 32), (18, 28, 52), (38, 22, 18), (12, 12, 16), (48, 20, 42)]
    wood_palettes = [
        ((78, 42, 22), (128, 76, 40)),  # classic mahogany
        ((46, 26, 16), (82, 48, 28)),  # dark walnut (cbaezp-like)
        ((122, 74, 34), (178, 122, 62)),  # blond/amber oak (Evolution/Klaus-like)
        ((28, 28, 34), (62, 64, 72)),  # matte black auto-roulette
        ((96, 34, 24), (154, 66, 44)),  # cherry rosewood
    ]
    img = Image.new("RGB", (size, size), rng.choice(bg_palettes))
    draw = ImageDraw.Draw(img)

    # Random camera elevation 22° - 90° and rotation
    elev_deg = rng.uniform(22.0, 90.0)
    aspect = math.sin(math.radians(elev_deg))
    rot_rad = rng.uniform(-0.32, 0.32)
    rx_out = size * rng.uniform(0.24, 0.45)
    ry_out = rx_out * aspect
    cx = size * rng.uniform(0.36, 0.64)
    cy = size * rng.uniform(0.36, 0.62)
    parallax_y = (1.0 - aspect) * rx_out * rng.uniform(0.05, 0.16)
    outer = EllipseModel(cx=cx, cy=cy, rx=rx_out, ry=ry_out, rot_rad=rot_rad)
    inner = EllipseModel(cx=cx, cy=cy + parallax_y, rx=rx_out * 0.71, ry=ry_out * 0.71, rot_rad=rot_rad)

    w_dark, w_light = rng.choice(wood_palettes)

    def ring_pts(el: EllipseModel, sc: float, steps: int = 72):
        return [el.polar_to_image(TWO_PI * k / steps, sc) for k in range(steps)]

    # Outer mahogany bowl + track groove + deflectors
    draw.polygon(ring_pts(outer, 1.16), fill=w_dark, outline=w_light)
    draw.polygon(ring_pts(outer, 1.04), fill=w_light)
    draw.polygon(ring_pts(outer, 0.96), fill=w_dark)
    draw.polygon(ring_pts(outer, 0.87), fill=w_light)

    # Optional neon / LED rim halo (like Saturn 7 / Cammegh Halo)
    if rng.random() < 0.25:
        halo_col = rng.choice([(220, 60, 160), (60, 210, 240), (240, 180, 50), (80, 240, 120)])
        draw.line(
            ring_pts(outer, 1.07) + [outer.polar_to_image(0.0, 1.07)], fill=halo_col, width=rng.randint(2, 5)
        )

    # 8 brass/chrome diamond deflectors
    def_col = rng.choice([(220, 186, 98), (210, 215, 224), (175, 145, 72)])
    for k in range(8):
        dx, dy = outer.polar_to_image(TWO_PI * k / 8.0 + 0.2, 0.86)
        dr = max(2.0, rx_out * 0.025)
        draw.ellipse([dx - dr, dy - dr, dx + dr, dy + dr], fill=def_col)

    # 37 pockets + metallic radial frets + white numeral cues
    rotor_theta = rng.uniform(0.0, TWO_PI)
    zero_box = None
    fret_col = rng.choice([(210, 215, 222), (226, 198, 120), (165, 170, 178)])
    for idx, num in enumerate(EUROPEAN_WHEEL):
        a0 = rotor_theta + (idx - 0.5) * POCKET_RAD
        a1 = rotor_theta + (idx + 0.5) * POCKET_RAD
        col_n = pocket_color(num)
        if col_n == "green":
            fill = (rng.randint(12, 38), rng.randint(135, 205), rng.randint(40, 82))
        elif col_n == "red":
            fill = (rng.randint(155, 215), rng.randint(22, 48), rng.randint(22, 48))
        else:
            fill = (rng.randint(14, 34), rng.randint(16, 36), rng.randint(20, 42))
        poly = [
            inner.polar_to_image(a0, 1.04),
            inner.polar_to_image(a1, 1.04),
            inner.polar_to_image(a1, 0.64),
            inner.polar_to_image(a0, 0.64),
        ]
        draw.polygon(poly, fill=fill, outline=fret_col)
        if num == 0:
            am = rotor_theta
            zx, zy = inner.polar_to_image(am, 0.85)
            p_t1 = inner.polar_to_image(am + POCKET_RAD * 0.65, 0.85)
            p_t2 = inner.polar_to_image(am - POCKET_RAD * 0.65, 0.85)
            p_r1 = inner.polar_to_image(am, 0.65)
            p_r2 = inner.polar_to_image(am, 1.04)
            zbw = max(14.0, abs(p_t1[0] - p_t2[0]), abs(p_r1[0] - p_r2[0])) * 1.15
            zbh = max(14.0, abs(p_t1[1] - p_t2[1]), abs(p_r1[1] - p_r2[1])) * 1.15
            # Draw small white "0" mark on pocket
            draw.ellipse([zx - 2.5, zy - 3.5, zx + 2.5, zy + 3.5], outline=(245, 245, 245), width=1)
            zero_box = (1, zx, zy, zbw, zbh)

    # Inner cone + central turret (brass / chrome / black auto-dome)
    cone_col = rng.choice([(135, 86, 42), (185, 148, 72), (38, 40, 46), (160, 165, 175)])
    draw.polygon(ring_pts(inner, 0.62), fill=cone_col, outline=fret_col)
    turret_h = (1.0 - aspect) * rx_out * rng.uniform(0.15, 0.45)
    t_r = rx_out * rng.uniform(0.10, 0.16)
    tur_col = rng.choice([(212, 176, 86), (205, 212, 222), (42, 44, 50)])
    draw.ellipse(
        [inner.cx - t_r, inner.cy - t_r * aspect - turret_h, inner.cx + t_r, inner.cy + t_r * aspect],
        fill=tur_col,
    )
    # Specular highlight on turret (HARD NEGATIVE for ball!)
    draw.ellipse(
        [
            inner.cx - t_r * 0.35,
            inner.cy - turret_h - t_r * 0.35,
            inner.cx + t_r * 0.2,
            inner.cy - turret_h + t_r * 0.1,
        ],
        fill=(248, 250, 255),
    )

    # Hard-negative metallic chrome glints on pocket ring / deflectors (teaches YOLO NOT to detect glare as ball!)
    for _ in range(rng.randint(2, 7)):
        ga = rng.uniform(0.0, TWO_PI)
        gr = rng.uniform(0.68, 1.12)
        gx, gy = inner.polar_to_image(ga, gr)
        gw = rng.uniform(2.0, 6.0)
        gh = rng.uniform(1.5, 4.5)
        draw.ellipse(
            [gx - gw, gy - gh, gx + gw, gy + gh],
            fill=(rng.randint(215, 255), rng.randint(215, 255), rng.randint(220, 255)),
        )

    # Hard-negative casino chips / betting felt outside wheel
    if rng.random() < 0.45:
        for _ in range(rng.randint(2, 5)):
            chx = rng.uniform(15, size - 15)
            chy = rng.uniform(15, size - 15)
            if outer.image_to_polar(chx, chy)[1] > 1.22:
                cr = rng.uniform(7, 14)
                draw.ellipse(
                    [chx - cr, chy - cr * 0.8, chx + cr, chy + cr * 0.8],
                    fill=(235, 235, 240),
                    outline=(40, 40, 48),
                )

    # Draw realistic rolling / dropping / settled white/ivory ball (with directional motion blur!)
    boxes: list[tuple[int, float, float, float, float]] = []
    if zero_box is not None:
        # Optional Copy-Paste real zero patch blend (30% chance) for authentic texture
        if real_zero_patches and rng.random() < 0.35:
            patch = rng.choice(real_zero_patches)
            pw = max(12, int(round(zero_box[3] * 0.85)))
            ph = max(12, int(round(zero_box[4] * 0.85)))
            p_pil = Image.fromarray(patch).resize((pw, ph), Image.Resampling.BILINEAR)
            mask = Image.new("L", (pw, ph), 0)
            ImageDraw.Draw(mask).ellipse([1, 1, pw - 2, ph - 2], fill=215)
            mask = mask.filter(ImageFilter.GaussianBlur(1.5))
            img.paste(p_pil, (int(zero_box[1] - pw // 2), int(zero_box[2] - ph // 2)), mask)
        boxes.append(zero_box)

    if rng.random() < 0.94:  # 6% empty-ball frames (idle table)
        ball_ang = rng.uniform(0.0, TWO_PI)
        mode = rng.random()
        if mode < 0.68:
            ball_r = rng.uniform(0.92, 1.03)  # outer track
            el_b = outer
        elif mode < 0.85:
            ball_r = rng.uniform(0.72, 0.91)  # dropping across apron
            el_b = outer
        else:
            ball_r = rng.uniform(0.75, 0.92)  # inside pocket
            el_b = inner
        bx, by = el_b.polar_to_image(ball_ang, ball_r)
        br = max(3.2, rx_out * rng.uniform(0.028, 0.048))

        # Subtle drop shadow
        draw.ellipse([bx - br + 1.5, by - br + 2.0, bx + br + 1.5, by + br + 2.0], fill=(20, 18, 16))
        # Directional motion-blur arc trail for fast-spinning ball!
        if mode < 0.72 and rng.random() < 0.65:
            trail_rad = rng.uniform(0.06, 0.19) * rng.choice([-1.0, 1.0])
            for step in range(4, 0, -1):
                tx, ty = el_b.polar_to_image(ball_ang - trail_rad * (step / 4.0), ball_r)
                fade = int(175 + (4 - step) * 18)
                draw.ellipse(
                    [tx - br * 0.88, ty - br * 0.88, tx + br * 0.88, ty + br * 0.88],
                    fill=(fade, fade, fade - 6),
                )

        if real_ball_patches and rng.random() < 0.45:
            bp = rng.choice(real_ball_patches)
            bsz = max(8, int(round(br * 2.2)))
            bp_pil = Image.fromarray(bp).resize((bsz, bsz), Image.Resampling.BILINEAR)
            m = Image.new("L", (bsz, bsz), 0)
            ImageDraw.Draw(m).ellipse([0, 0, bsz - 1, bsz - 1], fill=235)
            m = m.filter(ImageFilter.GaussianBlur(0.8))
            img.paste(bp_pil, (int(bx - bsz // 2), int(by - bsz // 2)), m)
        else:
            iv = rng.randint(220, 255)
            draw.ellipse(
                [bx - br, by - br, bx + br, by + br],
                fill=(iv, iv - rng.randint(0, 8), iv - rng.randint(0, 16)),
            )
            draw.ellipse([bx - br * 0.45, by - br * 0.45, bx + br * 0.1, by + br * 0.1], fill=(255, 255, 255))

        bb = max(14.0, br * 2.8)
        boxes.append((0, bx, by, bb, bb))

    arr = _apply_photometric_jitter(np.asarray(img), rng)
    if rng.random() < 0.30:
        arr = cv2.GaussianBlur(arr, (3, 3), rng.uniform(0.4, 1.0))
    return arr, boxes


def _draw_audit_sheet(
    samples: list[tuple[np.ndarray, list[tuple[int, float, float, float, float]], str]], out_path: Path
):
    if not samples:
        return
    cols, tw, th, hh = 4, 320, 240, 26
    rows = (len(samples) + cols - 1) // cols
    canvas = Image.new("RGB", (cols * tw, rows * (th + hh)), (16, 18, 24))
    draw = ImageDraw.Draw(canvas)
    for idx, (rgb, boxes, label) in enumerate(samples):
        r, c = divmod(idx, cols)
        x0, y0 = c * tw, r * (th + hh)
        h, w = rgb.shape[:2]
        vis = rgb.copy()
        for cls, cx, cy, bw, bh in boxes:
            col = (255, 130, 30) if cls == 0 else (40, 235, 90)
            cv2.rectangle(
                vis, (int(cx - bw / 2), int(cy - bh / 2)), (int(cx + bw / 2), int(cy + bh / 2)), col, 2
            )
        im = Image.fromarray(vis).resize((tw, th), Image.Resampling.BILINEAR)
        canvas.paste(im, (x0, y0 + hh))
        draw.rectangle([x0, y0, x0 + tw, y0 + hh], fill=(28, 32, 42))
        draw.text((x0 + 6, y0 + 5), label[:42], fill=(220, 235, 248))
    canvas.save(out_path, quality=88)


def main():
    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    for sub in ("images/train", "images/val", "labels/train", "labels/val"):
        (OUT_DIR / sub).mkdir(parents=True, exist_ok=True)

    cbaezp_model = None
    if CBAEZP_WEIGHTS.exists():
        from ultralytics import YOLO

        cbaezp_model = YOLO(str(CBAEZP_WEIGHTS))
        print("Loaded cbaezp MIT reference weights:", cbaezp_model.names)

    rng = random.Random(20261218)
    real_ball_patches: list[np.ndarray] = []
    real_zero_patches: list[np.ndarray] = []
    audit_real: list[tuple[np.ndarray, list[tuple[int, float, float, float, float]], str]] = []
    n_real_train = 0
    n_real_val = 0

    for tag, vp, tfps in TRAIN_REAL_VIDEOS:
        if not vp.exists():
            print(f"MISSING {vp}")
            continue
        frames_rgb, times = _read_video_cv2(vp, target_fps=tfps, max_edge=720, max_frames=360)
        zero_el, z_fit, zero_boxes = _extract_zero_orbit_and_model(frames_rgb, times, tag)
        if zero_el is None or zero_boxes is None:
            print(f"[WARN] zero orbit failed for {tag}, skipping")
            continue
        ball_boxes = _extract_ball_boxes_offline(frames_rgb, times, zero_el, tag, cbaezp_model=cbaezp_model)
        print(
            f"[{tag:11s}] frames={len(frames_rgb):3d} | zero_wr={z_fit[1]:+.2f} | "
            f"zero_lbl={len(zero_boxes):3d} | ball_lbl={len(ball_boxes):3d} | elev={zero_el.tilt_deg:.1f}°"
        )

        # Harvest real cropped patches for Copy-Paste augmentation
        for k in sorted(ball_boxes.keys())[::6]:
            bx, by, bw, bh = ball_boxes[k]
            h, w = frames_rgb[k].shape[:2]
            px0, py0 = max(0, int(bx - bw * 0.45)), max(0, int(by - bh * 0.45))
            px1, py1 = min(w, int(bx + bw * 0.45)), min(h, int(by + bh * 0.45))
            if px1 - px0 >= 8 and py1 - py0 >= 8:
                real_ball_patches.append(frames_rgb[k][py0:py1, px0:px1].copy())
        for k in sorted(zero_boxes.keys())[::10]:
            zx, zy, zw, zh = zero_boxes[k]
            h, w = frames_rgb[k].shape[:2]
            px0, py0 = max(0, int(zx - zw * 0.48)), max(0, int(zy - zh * 0.48))
            px1, py1 = min(w, int(zx + zw * 0.48)), min(h, int(zy + zh * 0.48))
            if px1 - px0 >= 10 and py1 - py0 >= 10:
                real_zero_patches.append(frames_rgb[k][py0:py1, px0:px1].copy())

        # Keep frames where BOTH ball and zero are confidently labeled (prevents unlabeled-ball false negatives!)
        valid_ks = sorted(set(ball_boxes.keys()) & set(zero_boxes.keys()))
        if not valid_ks:
            continue

        # Save 2 visual audit samples per training video
        for ak in (valid_ks[len(valid_ks) // 4], valid_ks[(3 * len(valid_ks)) // 4]):
            b = ball_boxes[ak]
            z = zero_boxes[ak]
            audit_real.append((frames_rgb[ak], [(0, *b), (1, *z)], f"{tag} f={ak} t={times[ak]:.1f}s"))

        # Time-contiguous 85/15 split within each training video (val = last 15% of frames)
        val_cut = int(len(valid_ks) * 0.85)
        for i, k in enumerate(valid_ks):
            split = "val" if i >= val_cut else "train"
            rgb = frames_rgb[k]
            h, w = rgb.shape[:2]
            b = ball_boxes[k]
            z = zero_boxes[k]
            boxes = [(0, *b), (1, *z)]

            # 1. Clean ROI-cropped letterbox 512x512 matching CoreML runtime!
            half = max(zero_el.rx, zero_el.ry) * rng.uniform(1.55, 2.05)
            jx = rng.uniform(-half * 0.10, half * 0.10) if split == "train" else 0.0
            jy = rng.uniform(-half * 0.10, half * 0.10) if split == "train" else 0.0
            cx0 = max(0, int(round(zero_el.cx + jx - half)))
            cy0 = max(0, int(round(zero_el.cy + jy - half)))
            cx1 = min(w, int(round(zero_el.cx + jx + half)))
            cy1 = min(h, int(round(zero_el.cy + jy + half)))
            img_roi, boxes_roi = _crop_and_remap(rgb, boxes, cx0, cy0, cx1, cy1, 512)
            if split == "train" and rng.random() < 0.70:
                img_roi = _apply_photometric_jitter(img_roi, rng)
            _save_yolo_sample(img_roi, boxes_roi, f"real_{tag}_roi_{k:04d}", split)
            if split == "train":
                n_real_train += 1
            else:
                n_real_val += 1

            # 2. For training frames: also emit 1 zoomed-out browser/casino embed (teaches small-wheel detection!)
            if split == "train" and i % 2 == 0:
                img_emb, boxes_emb = _embed_in_browser_canvas(
                    _apply_photometric_jitter(img_roi, rng), boxes_roi, rng, 512
                )
                _save_yolo_sample(img_emb, boxes_emb, f"real_{tag}_ui_{k:04d}", "train")
                n_real_train += 1

    # Generate 1,800 domain-randomized photorealistic multi-wheel images (1,620 train + 180 val)
    audit_synth = []
    for s_idx in range(1800):
        split = "val" if s_idx >= 1620 else "train"
        arr, boxes = _render_photorealistic_synthetic(rng, real_ball_patches, real_zero_patches, size=512)
        if split == "train" and rng.random() < 0.25:
            arr, boxes = _embed_in_browser_canvas(arr, boxes, rng, 512)
        _save_yolo_sample(arr, boxes, f"dr_{s_idx:04d}", split)
        if s_idx < 8:
            audit_synth.append((arr, boxes, f"domain_rand #{s_idx}"))

    _draw_audit_sheet(audit_real, OUT_DIR / "audit_real_labels.jpg")
    _draw_audit_sheet(audit_synth, OUT_DIR / "audit_domain_rand.jpg")

    data_yaml = f"""path: {OUT_DIR}
train: images/train
val: images/val
nc: 2
names:
  0: ball
  1: zero_pocket
"""
    (OUT_DIR / "data.yaml").write_text(data_yaml)
    print(
        f"DATASET READY: real_train={n_real_train}, real_val={n_real_val}, "
        f"dr_train=1620, dr_val=180, ball_patches={len(real_ball_patches)}, zero_patches={len(real_zero_patches)}"
    )
    print("Audit sheets:", OUT_DIR / "audit_real_labels.jpg", OUT_DIR / "audit_domain_rand.jpg")


if __name__ == "__main__":
    main()
