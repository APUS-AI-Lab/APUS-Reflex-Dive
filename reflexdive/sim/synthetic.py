"""Multi-angle synthetic European roulette video + acoustic benchmark generator.

Produces physically exact synthetic 30fps spins across arbitrary camera geometries:
- `overhead_90`: Pure top-down 90° camera
- `oblique_45`: Tilted 45° oblique camera with off-center framing and track/rotor parallax
- `steep_30`: Steep 30° side camera with strong perspective squash and height parallax
- `camera_cut`: Mid-spin camera angle jump (35° wide shot -> 80° close-up), mirroring real demos

Includes realistic synthesized PCM audio (rolling friction hum + revolution seam ticks +
deflector drop impact transient) and exact ground-truth outcome for causal benchmarking.
"""

from __future__ import annotations

import array
import math
import random
import sys
from dataclasses import dataclass

from PIL import Image, ImageDraw

from .roulette import (
    EUROPEAN_WHEEL,
    POCKET_RAD,
    RouletteParams,
    angle_to_pocket,
    ball_travel_and_speed,
    pocket_color,
    time_to_drop,
)
from .video_io import DecodedVideo, VideoMetadata
from .view_normalizer import TWO_PI, DualEllipseGeometry, EllipseModel, wrap_angle


@dataclass(frozen=True)
class SyntheticSpinTruth:
    angle_preset: str
    actual_pocket: int
    true_drop_t: float
    true_settle_t: float
    v0_rad_s: float
    omega_r_rad_s: float
    c0: float
    c1: float
    omega_drop: float
    bounce_pockets: float
    outer_ellipse: EllipseModel
    inner_ellipse: EllipseModel


def _geometry_for_preset(preset: str, w: int, h: int, *, post_cut: bool = False) -> DualEllipseGeometry:
    if preset == "camera_cut" and not post_cut:
        # Initial oblique wide shot
        outer = EllipseModel(cx=w * 0.46, cy=h * 0.54, rx=w * 0.34, ry=h * 0.23, rot_rad=-0.10)
        inner = EllipseModel(cx=w * 0.46, cy=h * 0.56, rx=w * 0.245, ry=h * 0.165, rot_rad=-0.10)
        return DualEllipseGeometry(outer, inner, w, h, 1.0, "synthetic_cut_wide")
    if preset == "camera_cut" and post_cut:
        # Close-up near-overhead shot after cut
        outer = EllipseModel(cx=w * 0.51, cy=h * 0.50, rx=w * 0.40, ry=h * 0.39, rot_rad=0.04)
        inner = EllipseModel(cx=w * 0.51, cy=h * 0.505, rx=w * 0.29, ry=h * 0.28, rot_rad=0.04)
        return DualEllipseGeometry(outer, inner, w, h, 1.0, "synthetic_cut_closeup")
    if preset == "oblique_45":
        # 45-degree oblique view with vertical track-to-rotor height parallax (cy offset)
        outer = EllipseModel(cx=w * 0.53, cy=h * 0.48, rx=w * 0.39, ry=h * 0.28, rot_rad=0.14)
        inner = EllipseModel(cx=w * 0.53, cy=h * 0.51, rx=w * 0.28, ry=h * 0.20, rot_rad=0.14)
        return DualEllipseGeometry(outer, inner, w, h, 1.0, "synthetic_oblique_45")
    if preset == "steep_30":
        # Steep 30-degree side view with strong ellipse squash + parallax
        outer = EllipseModel(cx=w * 0.48, cy=h * 0.50, rx=w * 0.42, ry=h * 0.21, rot_rad=-0.08)
        inner = EllipseModel(cx=w * 0.48, cy=h * 0.535, rx=w * 0.30, ry=h * 0.15, rot_rad=-0.08)
        return DualEllipseGeometry(outer, inner, w, h, 1.0, "synthetic_steep_30")
    # Default: overhead_90
    r = min(w, h) * 0.41
    outer = EllipseModel(cx=w * 0.5, cy=h * 0.5, rx=r, ry=r, rot_rad=0.0)
    inner = EllipseModel(cx=w * 0.5, cy=h * 0.5, rx=r * 0.72, ry=r * 0.72, rot_rad=0.0)
    return DualEllipseGeometry(outer, inner, w, h, 1.0, "synthetic_overhead_90")


def _draw_wheel_frame(
    w: int,
    h: int,
    geom: DualEllipseGeometry,
    rotor_theta: float,
    ball_theta: float,
    ball_r_norm: float,
    *,
    bg_tint: tuple[int, int, int] = (24, 30, 38),
) -> Image.Image:
    img = Image.new("RGB", (w, h), bg_tint)
    draw = ImageDraw.Draw(img)
    outer = geom.outer_track
    inner = geom.inner_rotor

    # Wooden outer rim and track groove
    def poly_ring(el: EllipseModel, r_scale: float, steps: int = 72) -> list[tuple[float, float]]:
        return [el.polar_to_image(TWO_PI * k / steps, r_scale) for k in range(steps)]

    draw.polygon(poly_ring(outer, 1.12), fill=(96, 56, 28), outline=(145, 96, 54))
    draw.polygon(poly_ring(outer, 1.02), fill=(68, 39, 20), outline=(120, 78, 42))
    draw.polygon(poly_ring(outer, 0.88), fill=(110, 68, 34))

    # 8 brass diamond deflectors on the wooden apron
    for k in range(8):
        ang = TWO_PI * k / 8.0
        dx, dy = outer.polar_to_image(ang, 0.86)
        draw.ellipse([dx - 3, dy - 3, dx + 3, dy + 3], fill=(208, 174, 92))

    # 37 European colored pocket wedges on the inner rotor
    for idx, num in enumerate(EUROPEAN_WHEEL):
        a0 = rotor_theta + (idx - 0.5) * POCKET_RAD
        a1 = rotor_theta + (idx + 0.5) * POCKET_RAD
        col_name = pocket_color(num)
        if col_name == "green":
            fill = (18, 178, 62)
        elif col_name == "red":
            fill = (176, 36, 36)
        else:
            fill = (24, 26, 32)
        p0 = inner.polar_to_image(a0, 1.02)
        p1 = inner.polar_to_image(a1, 1.02)
        p2 = inner.polar_to_image(a1, 0.58)
        p3 = inner.polar_to_image(a0, 0.58)
        draw.polygon([p0, p1, p2, p3], fill=fill, outline=(185, 162, 108))

    # Inner brass turret hub
    draw.polygon(poly_ring(inner, 0.56, steps=48), fill=(168, 134, 62), outline=(215, 184, 108))
    draw.polygon(poly_ring(inner, 0.22, steps=32), fill=(214, 185, 112))

    # Bright ivory ball: projected on outer_track while on rim, interpolated to inner_rotor after drop
    if ball_r_norm >= 0.85:
        bx, by = outer.polar_to_image(ball_theta, ball_r_norm)
    else:
        blend = max(0.0, min(1.0, (ball_r_norm - 0.72) / 0.13))
        ox, oy = outer.polar_to_image(ball_theta, ball_r_norm)
        ix, iy = inner.polar_to_image(ball_theta, max(0.70, ball_r_norm / 0.78))
        bx = blend * ox + (1.0 - blend) * ix
        by = blend * oy + (1.0 - blend) * iy

    br = max(4.2, min(outer.rx, outer.ry) * 0.048)
    draw.ellipse([bx - br, by - br, bx + br, by + br], fill=(252, 252, 248), outline=(218, 218, 210))
    return img


def _synthesize_spin_audio(
    duration_s: float,
    v0: float,
    c0: float,
    c1: float,
    t_drop: float,
    t_settle: float,
    *,
    sample_rate: int = 16_000,
    seed: int = 1,
) -> bytes:
    """Synthesize causal rolling friction + revolution seam tick + drop clatter PCM audio."""
    rng = random.Random(seed)
    n_samples = int(duration_s * sample_rate)
    out = array.array("h", [0] * n_samples)
    phase_rev = 0.0
    dt = 1.0 / float(sample_rate)

    for i in range(n_samples):
        t = i * dt
        val = 0.0
        if t < t_drop:
            _, v_t = ball_travel_and_speed(v0, c0, c1, t)
            freq_rev = v_t / TWO_PI
            phase_rev += freq_rev * dt
            # Subtle rolling friction noise proportional to speed
            hum = rng.uniform(-1.0, 1.0) * 0.08 * min(1.0, v_t / 6.0)
            # Periodic faint track seam tick once per revolution
            frac = phase_rev - math.floor(phase_rev)
            tick = (
                0.28 * math.exp(-frac * 45.0) * math.sin(2.0 * math.pi * 1650.0 * t) if frac < 0.08 else 0.0
            )
            val = hum + tick
        elif t < t_settle:
            # Deflector hit + settling pocket bounce clatter
            dt_d = t - t_drop
            env = math.exp(-dt_d * 4.5)
            clack = 0.72 * env * math.sin(2.0 * math.pi * 2200.0 * dt_d)
            rattle = 0.25 * env * rng.uniform(-1.0, 1.0)
            val = clack + rattle
        else:
            val = rng.uniform(-0.005, 0.005)
        out[i] = max(-32767, min(32767, int(val * 24000.0)))

    if sys.byteorder == "big":
        out.byteswap()
    return out.tobytes()


def generate_synthetic_spin(
    *,
    angle_preset: str = "overhead_90",
    seed: int = 42,
    width: int = 384,
    height: int = 288,
    fps: float = 30.0,
    true_params: RouletteParams | None = None,
    bounce_std_override: float | None = None,
) -> tuple[DecodedVideo, SyntheticSpinTruth]:
    """Generate a physically exact multi-angle synthetic roulette spin clip + ground truth."""
    rng = random.Random(seed)
    p = true_params if true_params is not None else RouletteParams()

    # Sample realistic single-wheel spin conditions (launch speed & rotor vary per spin;
    # wheel friction c0 & ball air drag c1 stay near the physical wheel constants ±2-3%).
    v0 = rng.uniform(5.2, 7.6)  # ~0.83 to 1.21 rev/s launch speed
    omega_r = -rng.uniform(1.05, 1.65)  # counter-rotating rotor (~0.17 to 0.26 rev/s)
    c0 = p.c0 * rng.uniform(0.97, 1.03)
    c1 = p.c1 * rng.uniform(0.97, 1.03)
    omega_drop = p.omega_drop
    flight_s = p.drop_flight_s
    b_std = p.bounce_std_pockets if bounce_std_override is None else bounce_std_override
    bounce_pockets = rng.gauss(p.bounce_mean_pockets, b_std)

    theta_b0 = rng.uniform(0.0, TWO_PI)
    theta_r0 = rng.uniform(0.0, TWO_PI)

    t_drop = time_to_drop(v0, omega_drop, c0, c1)
    t_settle = t_drop + flight_s
    duration_s = min(14.5, t_settle + 1.8)

    # Exact physical outcome
    drop_travel, _ = ball_travel_and_speed(v0, c0, c1, t_drop)
    ball_drop_ang = theta_b0 + drop_travel
    rotor_settle_ang = theta_r0 + omega_r * t_settle
    actual_pocket = angle_to_pocket(ball_drop_ang - rotor_settle_ang + bounce_pockets * POCKET_RAD)
    actual_idx = EUROPEAN_WHEEL.index(actual_pocket)

    cut_t = min(2.2, max(1.2, t_drop - 4.4)) if angle_preset == "camera_cut" else -1.0
    geom_pre = _geometry_for_preset(angle_preset, width, height, post_cut=False)
    geom_post = _geometry_for_preset(angle_preset, width, height, post_cut=True)

    n_frames = int(round(duration_s * fps))
    frames: list[tuple[float, Image.Image]] = []
    for k in range(n_frames):
        t = k / fps
        use_post = cut_t > 0 and t >= cut_t
        geom = geom_post if use_post else geom_pre
        bg = (18, 22, 28) if use_post else (28, 36, 46)
        rotor_th = wrap_angle(theta_r0 + omega_r * t)
        if t <= t_drop:
            travel, _ = ball_travel_and_speed(v0, c0, c1, t)
            ball_th = wrap_angle(theta_b0 + travel)
            ball_r = 0.96
        elif t < t_settle:
            frac = (t - t_drop) / max(0.1, flight_s)
            pocket_ang_now = wrap_angle(rotor_th + actual_idx * POCKET_RAD)
            # Smooth inward spiral + bounce onto target pocket
            d_ang = ((pocket_ang_now - wrap_angle(ball_drop_ang) + math.pi) % TWO_PI) - math.pi
            ball_th = wrap_angle(ball_drop_ang + d_ang * frac)
            ball_r = 0.96 - 0.24 * frac
        else:
            ball_th = wrap_angle(rotor_th + actual_idx * POCKET_RAD)
            ball_r = 0.72

        img = _draw_wheel_frame(width, height, geom, rotor_th, ball_th, ball_r, bg_tint=bg)
        frames.append((t, img))

    audio_pcm = _synthesize_spin_audio(duration_s, v0, c0, c1, t_drop, t_settle, seed=seed)
    meta = VideoMetadata(
        path=f"synthetic://{angle_preset}?seed={seed}",
        width=width,
        height=height,
        fps=fps,
        duration_s=round(duration_s, 3),
        frame_count=len(frames),
        has_audio=True,
        audio_sample_rate=16_000,
    )
    final_geom = geom_post if angle_preset == "camera_cut" else geom_pre
    truth = SyntheticSpinTruth(
        angle_preset=angle_preset,
        actual_pocket=actual_pocket,
        true_drop_t=round(t_drop, 3),
        true_settle_t=round(t_settle, 3),
        v0_rad_s=round(v0, 4),
        omega_r_rad_s=round(omega_r, 4),
        c0=round(c0, 4),
        c1=round(c1, 5),
        omega_drop=omega_drop,
        bounce_pockets=round(bounce_pockets, 3),
        outer_ellipse=final_geom.outer_track,
        inner_ellipse=final_geom.inner_rotor,
    )
    return DecodedVideo(meta=meta, frames=frames, audio_pcm=audio_pcm, audio_rate=16_000), truth
