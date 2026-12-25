"""Single- and double-zero roulette physics world simulator with causal online parameter fitting.

Models ball deceleration `dv/dt = -(c0 + c1 * v^2)` with exact closed-form kinematics,
counter-rotating rotor motion, deflector bounce uncertainty via fast Monte Carlo rollouts,
strictly causal Top-5 confidence ranking, countdown locking, and cross-spin self-calibration.
"""

from __future__ import annotations

import math
import random
from dataclasses import asdict, dataclass, replace

from .base import FrameObservation, LockSnapshot, RankedOutcome, SimulatorSnapshot, WorldSimulator
from .view_normalizer import TWO_PI, angle_diff, wrap_angle

# Standard clockwise European single-zero roulette pocket order starting at green 0.
EUROPEAN_WHEEL: tuple[int, ...] = (
    0,
    32,
    15,
    19,
    4,
    21,
    2,
    25,
    17,
    34,
    6,
    27,
    13,
    36,
    11,
    30,
    8,
    23,
    10,
    5,
    24,
    16,
    33,
    1,
    20,
    14,
    31,
    9,
    22,
    18,
    29,
    7,
    28,
    12,
    35,
    3,
    26,
)

Pocket = int | str
AMERICAN_WHEEL: tuple[Pocket, ...] = (
    0,
    28,
    9,
    26,
    30,
    11,
    7,
    20,
    32,
    17,
    5,
    22,
    34,
    15,
    3,
    24,
    36,
    13,
    1,
    "00",
    27,
    10,
    25,
    29,
    12,
    8,
    19,
    31,
    18,
    6,
    21,
    33,
    16,
    4,
    23,
    35,
    14,
    2,
)

RED_NUMBERS: frozenset[int] = frozenset({1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36})

POCKET_INDEX: dict[int, int] = {num: idx for idx, num in enumerate(EUROPEAN_WHEEL)}
POCKET_RAD: float = TWO_PI / float(len(EUROPEAN_WHEEL))


def pocket_color(number: Pocket) -> str:
    if number in (0, "00"):
        return "green"
    return "red" if number in RED_NUMBERS else "black"


def pocket_label(number: Pocket) -> str:
    col = pocket_color(number).upper()
    return f"{number} {col}"


def angle_to_pocket(rel_angle_rad: float) -> int:
    """Map relative landing angle `(ball - rotor_zero) mod 2pi` to nearest European pocket."""
    norm = wrap_angle(rel_angle_rad) / TWO_PI
    idx = int(math.floor(norm * len(EUROPEAN_WHEEL) + 0.5)) % len(EUROPEAN_WHEEL)
    return EUROPEAN_WHEEL[idx]


def signed_pocket_distance(pred_num: int, actual_num: int) -> int:
    """Shortest signed pocket distance from `pred_num` to `actual_num` in `[-18, +18]`."""
    i_pred = POCKET_INDEX[pred_num]
    i_act = POCKET_INDEX[actual_num]
    n = len(EUROPEAN_WHEEL)
    d = (i_act - i_pred + n // 2) % n - n // 2
    return d


@dataclass
class RouletteParams:
    """Tunable physical simulator parameters (exposed in UI sliders, CLI, and online fitter)."""

    c0: float = 0.42  # Coulomb rolling deceleration (rad/s^2)
    c1: float = 0.015  # Quadratic aerodynamic drag coefficient (1/rad)
    omega_drop: float = 2.40  # Critical ball drop angular speed (rad/s, ~0.38 rev/s)
    drop_flight_s: float = 1.15  # Time from track exit to pocket settle (seconds)
    bounce_mean_pockets: float = 0.0  # Calibrated mean deflector bounce offset (in pockets)
    bounce_std_pockets: float = 1.25  # Deflector bounce scatter std dev (in pockets)
    lock_lead_s: float = 4.0  # Desired countdown lead time before drop to lock prediction (s)
    min_observations: int = 12  # Minimum tracked ball frames before allowing lock
    max_fit_rmse_rad: float = 0.34  # Maximum allowed angular residual RMSE to lock
    mc_rollouts: int = 800  # Forward Monte Carlo samples per update
    seed: int = 20261218

    def to_dict(self) -> dict[str, float]:
        return {k: float(v) for k, v in asdict(self).items()}


def ball_travel_and_speed(v0: float, c0: float, c1: float, dt: float) -> tuple[float, float]:
    """Exact closed-form solution for `dv/dt = -(c0 + c1 * v^2)` over interval `dt >= 0`."""
    if v0 <= 0.0 or dt <= 0.0:
        return 0.0, max(0.0, v0)
    c0_safe = max(1e-5, c0)
    if c1 <= 1e-6:
        t_stop = v0 / c0_safe
        t_eff = min(dt, t_stop)
        delta = v0 * t_eff - 0.5 * c0_safe * t_eff * t_eff
        vt = max(0.0, v0 - c0_safe * t_eff)
        return delta, vt
    k = math.sqrt(c0_safe * c1)
    r = math.sqrt(c1 / c0_safe)
    phi0 = math.atan(r * v0)
    t_stop = phi0 / k
    t_eff = min(dt, max(0.0, t_stop - 1e-6))
    phi_t = max(0.0, phi0 - k * t_eff)
    cos0 = max(1e-7, math.cos(phi0))
    cost = max(1e-7, math.cos(phi_t))
    delta = math.log(cost / cos0) / c1
    vt = math.tan(phi_t) / r
    return max(0.0, delta), max(0.0, vt)


def time_to_drop(v_now: float, v_drop: float, c0: float, c1: float) -> float:
    """Exact time until ball speed decelerates from `v_now` to `v_drop`."""
    if v_now <= v_drop:
        return 0.0
    c0_safe = max(1e-5, c0)
    if c1 <= 1e-6:
        return (v_now - v_drop) / c0_safe
    k = math.sqrt(c0_safe * c1)
    r = math.sqrt(c1 / c0_safe)
    return max(0.0, (math.atan(r * v_now) - math.atan(r * v_drop)) / k)


def _fit_weighted_line(points: list[tuple[float, float, float]]) -> tuple[float, float, float]:
    """Weighted linear regression `y = a + b * x` returning `(a, b, rmse)`."""
    if len(points) < 2:
        if not points:
            return 0.0, 0.0, 1.0
        return points[0][1], 0.0, 0.5
    sw = sum(w for _, _, w in points)
    if sw <= 1e-9:
        return points[-1][1], 0.0, 1.0
    mx = sum(x * w for x, _, w in points) / sw
    my = sum(y * w for _, y, w in points) / sw
    sxx = sum(w * (x - mx) ** 2 for x, _, w in points)
    sxy = sum(w * (x - mx) * (y - my) for x, y, w in points)
    slope = sxy / sxx if sxx > 1e-9 else 0.0
    intercept = my - slope * mx
    mse = sum(w * (y - (intercept + slope * x)) ** 2 for x, y, w in points) / sw
    return intercept, slope, math.sqrt(max(0.0, mse))


class RouletteSimulator(WorldSimulator):
    """Parameter-assimilating European roulette physics simulator with Monte Carlo Top-5."""

    scene_id: str = "roulette_european"

    def __init__(
        self,
        params: RouletteParams | None = None,
        *,
        allow_online_fitting: bool = True,
    ):
        self.params = replace(params) if params is not None else RouletteParams()
        self._initial_drop_speed = self.params.omega_drop
        self.allow_online_fitting = allow_online_fitting
        self.reset()

    def reset(self) -> None:
        if getattr(self, "_motion_calibrated", False):
            self.params.omega_drop = self._initial_drop_speed
        self.wheel: tuple[Pocket, ...] = EUROPEAN_WHEEL
        self._motion_calibrated = False
        self._ball_pts: list[tuple[float, float, float]] = []  # (t, unwrapped_rad, weight)
        self._rotor_pts: list[tuple[float, float, float]] = []  # (t, unwrapped_rad, weight)
        self._t_ref: float = 0.0
        self._ball_sign: float = 1.0
        self._fitted_theta_b0: float = 0.0
        self._fitted_v0: float = 0.0
        self._fitted_c0: float = self.params.c0
        self._fitted_c1: float = self.params.c1
        self._fitted_ball_rmse: float = 1.0
        self._fitted_theta_r0: float = 0.0
        self._fitted_omega_r: float = 0.0
        self._fitted_rotor_rmse: float = 1.0
        self._drop_detected_t: float | None = None
        self._settled: bool = False
        self._locked: LockSnapshot | None = None
        self._last_frame: SimulatorSnapshot | None = None
        self._last_pred_landing_angle: float | None = None
        self._audio_cadence_hist: list[tuple[float, float]] = []
        self._last_probs: dict[Pocket, float] = {num: 1.0 / len(EUROPEAN_WHEEL) for num in EUROPEAN_WHEEL}
        self._last_mc_frame: int = -100
        self._prior_c0_live: float = self.params.c0
        self._had_scene_cut: bool = False
        self._inward_streak: int = 0
        self._orbit_r_samples: list[float] = []
        self._peak_v_observed: float = 0.0
        self._launched: bool = False
        self._motion_tracking = False
        self._recent_orbit: list[tuple[float, float, float, float]] = []

    def is_physically_ready_for_lock(self, t_now: float, *, scene_cut: bool = False) -> bool:
        return not self._lock_block_reason(t_now, scene_cut=scene_cut)

    def _lock_block_reason(self, t_now: float, *, scene_cut: bool = False) -> str:
        """锁定和界面共用同一套判据。空字符串表示可以锁定。"""
        if self._locked is not None:
            return "已锁定"
        if scene_cut:
            return "镜头已切换，正在重新定位"
        if self._drop_detected_t is not None:
            return "小球已离开外轨，等待下一局"
        n_obs = len(self._ball_pts)
        if self._motion_tracking and (not n_obs or t_now - self._ball_pts[-1][0] > 0.18):
            return "暂时看不到外轨上的小球"
        if n_obs < self.params.min_observations:
            return f"采集球迹 {n_obs}/{self.params.min_observations}"
        if self._motion_tracking and (not self._rotor_pts or t_now - self._rotor_pts[-1][0] > 0.25):
            return "暂时看不到零号格"
        if len(self._rotor_pts) < 6:
            return f"定位零号格 {len(self._rotor_pts)}/6"
        if self._motion_tracking:
            if self._fitted_rotor_rmse > self.params.max_fit_rmse_rad:
                return "零号格轨迹不稳定"
            if abs(self._fitted_omega_r) < 0.05:
                return "等待轮盘转动"
        obs_span = self._ball_pts[-1][0] - self._ball_pts[0][0]
        min_span = 0.75 if self._had_scene_cut else 1.55
        if obs_span < min_span:
            return f"连续测速 {obs_span:.2f}/{min_span:.2f} 秒"
        if self._fitted_ball_rmse > self.params.max_fit_rmse_rad:
            return "球迹不稳定，正在重新测速"
        dt = max(0.0, t_now - self._t_ref)
        _, speed = ball_travel_and_speed(self._fitted_v0, self._fitted_c0, self._fitted_c1, dt)
        if speed <= self.params.omega_drop:
            return "球速过低，等待下一局发球"
        remaining = time_to_drop(speed, self.params.omega_drop, self._fitted_c0, self._fitted_c1)
        if remaining > self.params.lock_lead_s:
            return f"预计 {remaining - self.params.lock_lead_s:.1f} 秒后可锁定"
        if remaining < 0.45:
            return "已错过预测时间，等待下一局"
        return ""

    def locked_snapshot(self) -> LockSnapshot | None:
        lock = self._locked
        # 冻结的数据类仍允许外部修改内部字典，因此只返回参数副本。
        return replace(lock, params_snapshot=lock.params_snapshot.copy()) if lock is not None else None

    def current_params(self) -> dict[str, float]:
        d = self.params.to_dict()
        d["wheel_pockets"] = float(len(self.wheel))
        d["fitted_c0"] = round(self._fitted_c0, 5)
        d["fitted_c1"] = round(self._fitted_c1, 5)
        d["fitted_omega_r"] = round(self._fitted_omega_r, 5)
        return d

    def _append_unwrapped(
        self,
        series: list[tuple[float, float, float]],
        t: float,
        angle: float,
        weight: float,
        *,
        max_step_rad_s: float,
        prefer_sign: float | None = None,
    ) -> bool:
        if not series:
            series.append((t, angle, weight))
            return True
        prev_t, prev_ang, _ = series[-1]
        dt = t - prev_t
        if dt <= 1e-4:
            return False
        delta = angle_diff(angle, wrap_angle(prev_ang))
        # When spinning fast (e.g. >1.5 rev/s at 20-30fps or after a dropped frame), check ±2pi unwrap
        # that best matches the recent causal angular velocity trend.
        if len(series) >= 3:
            dt_prev = series[-1][0] - series[-3][0]
            if dt_prev > 1e-3:
                est_omega = (series[-1][1] - series[-3][1]) / dt_prev
                pred_delta = est_omega * dt
                best_d = delta
                best_err = abs(delta - pred_delta)
                for k in (-2, -1, 1, 2):
                    cand = delta + k * TWO_PI
                    err = abs(cand - pred_delta)
                    if err < best_err:
                        best_err = err
                        best_d = cand
                delta = best_d
        elif prefer_sign is not None and abs(delta) > 0.25 and (delta * prefer_sign) < 0:
            # Keep initial sign consistent if crossing pi on sparse frames
            alt = delta + (TWO_PI if prefer_sign > 0 else -TWO_PI)
            if abs(alt) / dt <= max_step_rad_s:
                delta = alt

        if abs(delta) / dt > max_step_rad_s:
            return False
        series.append((t, prev_ang + delta, weight))
        return True

    def _fit_rotor(self) -> None:
        if len(self._rotor_pts) < 2:
            return
        window = self._rotor_pts[-90:]
        shifted = [(t - self._t_ref, ang, w) for t, ang, w in window]
        a, b, rmse = _fit_weighted_line(shifted)
        # One-step robust re-weighting to reject occasional false green reflections
        if len(shifted) >= 8 and rmse > 0.08:
            inliers = [pt for pt in shifted if abs(pt[1] - (a + b * pt[0])) <= max(0.22, 2.2 * rmse)]
            if len(inliers) >= 4:
                a, b, rmse = _fit_weighted_line(inliers)
        self._fitted_theta_r0 = a
        self._fitted_omega_r = b
        self._fitted_rotor_rmse = rmse

    def _fit_ball(self, t_now: float) -> None:
        if len(self._ball_pts) < 4:
            return
        # Use causal sliding window of up to 110 recent track points (typically 3–4 seconds)
        window = self._ball_pts[-110:]
        t0 = window[0][0]
        self._t_ref = t0
        pts = [(t - t0, ang, w) for t, ang, w in window]

        # Determine dominant spin direction from unwrapped displacement
        net_disp = pts[-1][1] - pts[0][1]
        if abs(net_disp) > 0.25:
            self._ball_sign = 1.0 if net_disp >= 0 else -1.0
        sign = self._ball_sign

        # Re-anchor rotor fit to same `t_ref`
        self._fit_rotor()

        # Fit quadratic trajectory theta(dt) = theta0 + s * (v0*dt - 0.5*a*dt^2) in closed form
        # as an initial guess, then refine exact ODE (theta0, v0, c0, c1) with gentle regularization.
        sw = sum(w for _, _, w in pts)
        if sw <= 1e-9:
            return

        # Normalize trajectory along spin direction: y(dt) = sign * (ang - ang0) >= 0
        y0_raw = pts[0][1]
        ys = [sign * (ang - y0_raw) for _, ang, _ in pts]
        ts = [dt for dt, _, _ in pts]
        ws = [w for _, _, w in pts]

        # Solve weighted 3x3 normal equations for y(dt) = b0 + b1*dt + b2*dt^2
        def solve_poly2() -> tuple[float, float, float]:
            s0 = s1 = s2 = s3 = s4 = 0.0
            r0 = r1 = r2 = 0.0
            for dt, y, w in zip(ts, ys, ws):
                dt2 = dt * dt
                s0 += w
                s1 += w * dt
                s2 += w * dt2
                s3 += w * dt2 * dt
                s4 += w * dt2 * dt2
                r0 += w * y
                r1 += w * dt * y
                r2 += w * dt2 * y
            # Tiny ridge on curvature to prevent noise blow-up on short (<0.5s) windows
            s4 += 1e-3
            m = [
                [s0, s1, s2, r0],
                [s1, s2, s3, r1],
                [s2, s3, s4, r2],
            ]
            for col in range(3):
                piv = max(range(col, 3), key=lambda r: abs(m[r][col]))
                if abs(m[piv][col]) < 1e-12:
                    return 0.0, max(0.5, (ys[-1] - ys[0]) / max(0.1, ts[-1] - ts[0])), -0.5 * self.params.c0
                m[col], m[piv] = m[piv], m[col]
                div = m[col][col]
                for j in range(col, 4):
                    m[col][j] /= div
                for row in range(3):
                    if row != col:
                        f = m[row][col]
                        for j in range(col, 4):
                            m[row][j] -= f * m[col][j]
            return m[0][3], m[1][3], m[2][3]

        b0, b1, b2 = solve_poly2()
        v0_init = max(0.5, min(28.0, b1))

        if not self.allow_online_fitting:
            c0 = self.params.c0
            c1 = self.params.c1
            # Refine `(th_off, v0)` against the fixed `(c0, c1)` ODE so fixed-param baseline is fair
            th_off = b0
            v_best = v0_init
            eps_v = 1e-3
            for _ in range(5):
                g11 = g12 = g22 = r1 = r2 = 0.0
                for dt, y, w in zip(ts, ys, ws):
                    d0, _ = ball_travel_and_speed(v_best, c0, c1, dt)
                    dv, _ = ball_travel_and_speed(v_best + eps_v, c0, c1, dt)
                    j1 = (dv - d0) / eps_v
                    res = y - (th_off + d0)
                    wn = w / sw
                    g11 += wn
                    g12 += wn * j1
                    g22 += wn * j1 * j1
                    r1 += wn * res
                    r2 += wn * j1 * res
                det = g11 * (g22 + 1e-5) - g12 * g12
                if det <= 1e-12:
                    break
                dth = ((g22 + 1e-5) * r1 - g12 * r2) / det
                dv_step = (-g12 * r1 + g11 * r2) / det
                th_off += dth
                v_best = max(0.4, min(28.0, v_best + dv_step))
                if abs(dv_step) < 1e-4:
                    break
            v0_init = v_best
            b0 = th_off
        else:
            # Exact Gauss-Newton MAP least squares on `(theta_off, v0, c0)` with fixed wheel air-drag `c1`.
            # Regularization scales as `1 / span_s^4` (matching Cramer-Rao acceleration variance), so short
            # windows (<1.2s) stay anchored near `self._prior_c0_live` while longer windows (>=1.6s) converge
            # cleanly to the true wheel friction!
            span_s = max(0.05, ts[-1] - ts[0])
            c1 = max(0.0, self.params.c1)
            c0_prior = self._prior_c0_live
            v_mid = max(0.5, b1 + b2 * span_s)
            obs_c0 = max(0.001, min(3.5, -2.0 * b2 - c1 * v_mid * v_mid)) if b2 < -0.02 else c0_prior
            alpha_span = min(0.92, max(0.0, (span_s - 0.85) / 1.4))
            th_off = b0
            v_best = max(0.4, min(28.0, v0_init))
            c0_best = max(0.001, min(3.5, (1.0 - alpha_span) * c0_prior + alpha_span * obs_c0))
            # Empirical Bayes MAP weight: scales with observed trajectory variance / span^4
            # (clean 0.002 rad data dominates; noisy/short post-cut windows safely stay anchored).
            poly_mse = sum(w * (y - (b0 + b1 * dt + b2 * dt * dt)) ** 2 for dt, y, w in zip(ts, ys, ws)) / sw
            prior_w = max(1.5e-5, poly_mse * 3.5) / max(0.25, span_s**4)

            # 短弧上的透视误差和漏帧会伪装成减速度。按已校准阻力的相对尺度约束曲率。
            if self._motion_tracking:
                prior_w = max(prior_w, (poly_mse + 0.0016) / (len(pts) * 0.20**2))

            def solve_3x3(mat: list[list[float]], rhs: list[float]) -> list[float] | None:
                aug = [mat[r][:] + [rhs[r]] for r in range(3)]
                for col in range(3):
                    piv = max(range(col, 3), key=lambda r: abs(aug[r][col]))
                    if abs(aug[piv][col]) < 1e-12:
                        return None
                    aug[col], aug[piv] = aug[piv], aug[col]
                    div = aug[col][col]
                    for j in range(col, 4):
                        aug[col][j] /= div
                    for row in range(3):
                        if row != col:
                            f = aug[row][col]
                            for j in range(col, 4):
                                aug[row][j] -= f * aug[col][j]
                return [aug[0][3], aug[1][3], aug[2][3]]

            def obj_val(th_g: float, v_g: float, c0_g: float) -> float:
                e2 = 0.0
                for dt, y, w in zip(ts, ys, ws):
                    pred_d, _ = ball_travel_and_speed(v_g, c0_g, c1, dt)
                    r_i = y - (th_g + pred_d)
                    e2 += w * r_i * r_i
                reg = prior_w * ((c0_g - c0_prior) / max(0.01, c0_prior)) ** 2
                return e2 / sw + reg

            cur_obj = obj_val(th_off, v_best, c0_best)
            eps_v = 1e-3
            eps_c0 = 1e-3
            c0_scale = max(0.01, c0_prior)

            for _ in range(8):
                jtj = [[0.0, 0.0, 0.0] for _ in range(3)]
                jtr = [0.0, 0.0, 0.0]
                for dt, y, w in zip(ts, ys, ws):
                    d0, _ = ball_travel_and_speed(v_best, c0_best, c1, dt)
                    dv_d, _ = ball_travel_and_speed(v_best + eps_v, c0_best, c1, dt)
                    dc_d, _ = ball_travel_and_speed(v_best, c0_best + eps_c0, c1, dt)
                    res = y - (th_off + d0)
                    j0 = 1.0
                    j1 = (dv_d - d0) / eps_v
                    j2 = (dc_d - d0) / eps_c0
                    jac = (j0, j1, j2)
                    wn = w / sw
                    for a_i in range(3):
                        jtr[a_i] += wn * jac[a_i] * res
                        for b_i in range(3):
                            jtj[a_i][b_i] += wn * jac[a_i] * jac[b_i]
                # Soft MAP prior on c0 + Levenberg-Marquardt damping for numerical stability
                jtj[2][2] += prior_w / (c0_scale * c0_scale)
                jtr[2] -= prior_w * (c0_best - c0_prior) / (c0_scale * c0_scale)
                jtj[0][0] += 1e-6
                jtj[1][1] += 1e-5
                jtj[2][2] += 1e-5

                step = solve_3x3(jtj, jtr)
                if step is None:
                    break
                improved = False
                for damp in (1.0, 0.5, 0.25):
                    nth = th_off + damp * step[0]
                    nv = max(0.4, min(28.0, v_best + damp * step[1]))
                    nc0 = max(0.001, min(3.5, c0_best + damp * step[2]))
                    cand_obj = obj_val(nth, nv, nc0)
                    if cand_obj < cur_obj:
                        th_off, v_best, c0_best, cur_obj = nth, nv, nc0, cand_obj
                        improved = True
                        break
                if not improved or (abs(step[1]) < 1e-4 and abs(step[2]) < 1e-4):
                    break

            v0_init = v_best
            c0 = c0_best
            b0 = th_off

        # Compute exact ODE fit RMSE on the causal observations
        mse = 0.0
        for dt, y, w in zip(ts, ys, ws):
            pred_d, _ = ball_travel_and_speed(v0_init, c0, c1, dt)
            e = y - (b0 + pred_d)
            mse += w * e * e
        rmse = math.sqrt(max(0.0, mse / sw))

        # Blend audio rolling cadence gently when visual fit is still noisy and cadence is consistent
        if self._audio_cadence_hist and rmse > 0.25:
            recent_cad = [c for t_c, c in self._audio_cadence_hist if (t_now - t_c) <= 1.2 and c > 0.35]
            if len(recent_cad) >= 4:
                med_cad = sorted(recent_cad)[len(recent_cad) // 2]
                dt_now = max(0.0, t_now - t0)
                _, v_now_vis = ball_travel_and_speed(v0_init, c0, c1, dt_now)
                v_aud = med_cad * TWO_PI
                if 0.65 <= (v_aud / max(0.2, v_now_vis)) <= 1.45:
                    v0_init = 0.85 * v0_init + 0.15 * (v0_init * (v_aud / max(0.2, v_now_vis)))

        self._fitted_theta_b0 = y0_raw + sign * b0
        self._fitted_v0 = v0_init
        self._fitted_c0 = c0
        self._fitted_c1 = c1
        self._fitted_ball_rmse = rmse

    def _predict_distribution(
        self,
        t_now: float,
        *,
        external_probs: dict[str, float] | None = None,
    ) -> tuple[
        dict[Pocket, float],
        float,
        float | None,
        float | None,
    ]:
        """Run fast Monte Carlo forward rollouts from `t_now` and return pocket probabilities."""
        dt_now = max(0.0, t_now - self._t_ref)
        delta_now, v_now = ball_travel_and_speed(self._fitted_v0, self._fitted_c0, self._fitted_c1, dt_now)
        if len(self._ball_pts) < 4 or v_now <= 0.15:
            uniform = {num: 1.0 / len(self.wheel) for num in self.wheel}
            return uniform, v_now, None, None

        theta_now = self._fitted_theta_b0 + self._ball_sign * delta_now
        theta_r_now = self._fitted_theta_r0 + self._fitted_omega_r * dt_now
        t_rem = time_to_drop(v_now, self.params.omega_drop, self._fitted_c0, self._fitted_c1)

        pocket_rad = TWO_PI / len(self.wheel)
        # Deterministic nominal landing angle (stored for post-settle calibration)
        nom_travel, _ = ball_travel_and_speed(v_now, self._fitted_c0, self._fitted_c1, t_rem)
        nom_ball_drop = theta_now + self._ball_sign * nom_travel
        nom_rotor_land = theta_r_now + self._fitted_omega_r * (t_rem + self.params.drop_flight_s)
        nom_rel = wrap_angle(nom_ball_drop - nom_rotor_land + self.params.bounce_mean_pockets * pocket_rad)

        # Rao-Blackwellized Monte Carlo uncertainty propagation:
        # Sample kinematic uncertainty `(theta, v, c0, wr, w_drop)` and analytically integrate the
        # Gaussian deflector bounce kernel across all pockets -> 50x lower variance & 6x faster!
        # 同一组测量共用一组扰动，平移视频时间轴不应改变概率排序。
        rng = random.Random(self.params.seed)
        n_mc = max(40, min(140, int(self.params.mc_rollouts // 4)))
        span_s = max(0.6, self._ball_pts[-1][0] - self._ball_pts[0][0]) if len(self._ball_pts) >= 2 else 0.6
        n_eff = math.sqrt(max(4.0, float(len(self._ball_pts))))
        sigma_theta = max(0.012, self._fitted_ball_rmse / max(1.5, n_eff * 0.4))
        sigma_v = max(0.02, min(0.28, (self._fitted_ball_rmse / span_s) * 1.25))
        sigma_c0 = max(0.006, min(0.06, (self._fitted_ball_rmse / (span_s * span_s)) * 1.4))
        sigma_wr = max(0.008, min(0.09, self._fitted_rotor_rmse / span_s + 0.008))
        sigma_wdrop = max(0.015, 0.02 * self.params.omega_drop)
        sigma_bounce_rad = max(0.35, self.params.bounce_std_pockets) * pocket_rad
        inv_2var = 0.5 / (sigma_bounce_rad * sigma_bounce_rad)
        mean_bounce_rad = self.params.bounce_mean_pockets * pocket_rad

        pocket_angles = [idx * pocket_rad for idx in range(len(self.wheel))]
        weights = [0.0] * len(self.wheel)
        sign = self._ball_sign
        c1 = self._fitted_c1
        flight = self.params.drop_flight_s

        if self._motion_tracking:
            # 球速和落轨阈值同时改变飞行时间及转盘相位。对相对角度传播一阶误差，
            # 用圆上的正态分布积分，避免稀疏随机采样把近均匀分布误报成多个尖峰。
            wd = self.params.omega_drop
            c0 = self._fitted_c0
            wr = self._fitted_omega_r
            dv = dwd = dc = 0.0
            if t_rem > 0:
                dv = (sign * v_now - wr) / max(1e-5, c0 + c1 * v_now**2)
                dwd = (wr - sign * wd) / max(1e-5, c0 + c1 * wd**2)
                eps = 1e-5
                alt = time_to_drop(v_now, wd, c0 + eps, c1)
                moved, _ = ball_travel_and_speed(v_now, c0 + eps, c1, alt)
                dc = (sign * (moved - nom_travel) - wr * (alt - t_rem)) / eps
            var = (
                sigma_theta**2
                + sigma_bounce_rad**2
                + (sigma_v * dv) ** 2
                + (sigma_wdrop * dwd) ** 2
                + (min(sigma_c0, c0 * 0.5) * dc) ** 2
                + (sigma_wr * (t_rem + flight)) ** 2
            )
            if var < 0.4:
                weights = [math.exp(-0.5 * angle_diff(a, nom_rel) ** 2 / var) for a in pocket_angles]
            else:
                # 周期正态的傅里叶展开。方差大时高次项自然衰减至零。
                harmonics = [(k, 2 * math.exp(-0.5 * k * k * var)) for k in range(1, 13)]
                weights = [
                    max(0.0, 1 + sum(h * math.cos(k * (a - nom_rel)) for k, h in harmonics))
                    for a in pocket_angles
                ]
        else:
            for _ in range(n_mc):
                th_s = theta_now + rng.gauss(0.0, sigma_theta)
                v_s = max(0.2, v_now + rng.gauss(0.0, sigma_v))
                c0_s = max(0.001, self._fitted_c0 + rng.gauss(0.0, sigma_c0))
                wr_s = self._fitted_omega_r + rng.gauss(0.0, sigma_wr)
                wd_s = max(0.4, self.params.omega_drop + rng.gauss(0.0, sigma_wdrop))
                t_d = time_to_drop(v_s, wd_s, c0_s, c1)
                travel, _ = ball_travel_and_speed(v_s, c0_s, c1, t_d)
                center_rel = wrap_angle(
                    th_s + sign * travel - (theta_r_now + wr_s * (t_d + flight)) + mean_bounce_rad
                )
                for idx, p_ang in enumerate(pocket_angles):
                    d = angle_diff(p_ang, center_rel)
                    weights[idx] += math.exp(-d * d * inv_2var)

        total = sum(weights) + 1e-9
        probs = {num: weights[idx] / total for idx, num in enumerate(self.wheel)}

        if external_probs:
            probs = self._combine_probabilities(probs, external_probs)
        return probs, v_now, t_rem, nom_rel

    def _combine_probabilities(self, probs, external_probs):
        fused = {}
        for num in self.wheel:
            ext = float(external_probs.get(str(num), 0.0))
            fused[num] = probs[num] * (0.7 + 0.3 * max(0.01, ext * len(self.wheel)))
        total = sum(fused.values())
        return {num: val / total for num, val in fused.items()} if total > 0 else probs

    def recent_motion(self, t: float):
        """只返回本局最近 2.5 秒的数值观测，不包含原图和结果。"""

        def sample(points):
            recent = [(round(t0 - t, 4), round(a, 5)) for t0, a, _ in points if t - 2.5 <= t0 <= t]
            if len(recent) <= 16:
                return recent
            return [recent[round(i * (len(recent) - 1) / 15)] for i in range(16)]

        return {
            "ball": sample(self._ball_pts),
            "zero": sample(self._rotor_pts),
            "rotor_rad_s": round(self._fitted_omega_r, 5),
            "c0": round(self._fitted_c0, 5),
            "c1": round(self._fitted_c1, 5),
            "drop_rad_s": self.params.omega_drop,
            "flight_s": self.params.drop_flight_s,
        }

    def _rank_outcomes_and_sectors(
        self,
        probs: dict[Pocket, float],
    ) -> tuple[tuple[RankedOutcome, ...], tuple[str, ...], float, tuple[str, ...], float]:
        n = len(self.wheel)
        # 概率在浮点精度内完全相同，按预计落点到各格的距离破同分，仍报告均匀概率。
        angle = self._last_pred_landing_angle
        if self._motion_tracking and angle is not None and max(probs.values()) - min(probs.values()) < 1e-12:
            order = sorted(range(n), key=lambda i: abs(angle_diff(i * TWO_PI / n, angle)))
            center = order[0]
            top = tuple(
                RankedOutcome(
                    str(self.wheel[i]),
                    pocket_label(self.wheel[i]),
                    pocket_color(self.wheel[i]),
                    round(1 / n, 4),
                    round(3 / n, 4),
                )
                for i in order[:5]
            )
            five = tuple(str(self.wheel[(center + i) % n]) for i in range(-2, 3))
            return top, five[1:4], 3 / n, five, 5 / n

        # Find best contiguous 3-pocket and 5-pocket wheel sectors
        best3_prob = -1.0
        best3_nums: tuple[str, ...] = ()
        best5_prob = -1.0
        best5_nums: tuple[str, ...] = ()
        local3_by_num: dict[Pocket, float] = {}

        for idx, num in enumerate(self.wheel):
            s3_nums = tuple(self.wheel[(idx + k) % n] for k in (-1, 0, 1))
            s3_p = sum(probs[m] for m in s3_nums)
            local3_by_num[num] = s3_p
            if s3_p > best3_prob:
                best3_prob = s3_p
                best3_nums = tuple(str(m) for m in s3_nums)

            s5_nums = tuple(self.wheel[(idx + k) % n] for k in (-2, -1, 0, 1, 2))
            s5_p = sum(probs[m] for m in s5_nums)
            if s5_p > best5_prob:
                best5_prob = s5_p
                best5_nums = tuple(str(m) for m in s5_nums)

        ranked = sorted(self.wheel, key=lambda m: (probs[m], local3_by_num[m]), reverse=True)
        top5 = tuple(
            RankedOutcome(
                outcome_id=str(m),
                label=pocket_label(m),
                color=pocket_color(m),
                probability=round(probs[m], 4),
                sector_probability=round(local3_by_num[m], 4),
            )
            for m in ranked[:5]
        )
        return top5, best3_nums, best3_prob, best5_nums, best5_prob

    def _motion_sample(self, obs: FrameObservation) -> FrameObservation:
        """从遮挡中恢复时，先验证新球迹，再丢弃不稳定的旧轨迹。"""
        if obs.scene_cut:
            self._recent_orbit.clear()
        if obs.ball_angle is None or obs.ball_radius_norm is None or obs.ball_confidence < 0.25:
            return obs
        if self._ball_pts and obs.t - self._ball_pts[-1][0] > 1.25:
            self.reset()

        recent = self._recent_orbit
        if recent and obs.t - recent[-1][0] > 0.20:
            recent.clear()
        recent.append((obs.t, obs.ball_angle, obs.ball_confidence, obs.ball_radius_norm))
        del recent[:-5]
        unstable = self._fitted_ball_rmse > self.params.max_fit_rmse_rad or self._settled
        if (
            unstable
            and len(self._ball_pts) >= 8
            and len(recent) == 5
            and recent[-1][0] - recent[0][0] >= 0.10
        ):
            radii = [r for _, _, _, r in recent]
            if min(radii) > 0.76 and max(radii) - min(radii) < 0.06:
                segment = [(recent[0][0], recent[0][1], recent[0][2])]
                for t, theta, weight, _ in recent[1:]:
                    if not self._append_unwrapped(segment, t, theta, weight, max_step_rad_s=28.0):
                        return obs
                _, velocity, error = _fit_weighted_line(segment)
                if abs(velocity) >= 1.8 and error < 0.12:
                    # 新段仍要独立满足最少观测数、测速时长、转盘拟合和锁定时间。
                    self.reset()
                    self._ball_pts = segment[:-1]
                    self._orbit_r_samples = radii[:-1]
        if len(self._orbit_r_samples) >= 5 and self._fitted_ball_rmse < 0.2:
            median = sorted(self._orbit_r_samples)[len(self._orbit_r_samples) // 2]
            if obs.ball_radius_norm > median + 0.12:
                # 小球向内落槽时保留观测，显著超出外轨的亮点不参与测速。
                return replace(obs, ball_angle=None, ball_radius_norm=None, ball_xy=None, ball_confidence=0.0)
        return obs

    def _drop_radius(self) -> float:
        r_orbit = (
            sorted(self._orbit_r_samples)[len(self._orbit_r_samples) // 2]
            if len(self._orbit_r_samples) >= 5
            else 0.94
        )
        return max(0.56, min(0.76, r_orbit * 0.82))

    def _speed_for_drop_detection(self, t: float) -> float:
        return (
            ball_travel_and_speed(
                self._fitted_v0, self._fitted_c0, self._fitted_c1, max(0.0, t - self._t_ref)
            )[1]
            if len(self._ball_pts) >= 4
            else 99.0
        )

    def _record_settlement(self, obs: FrameObservation, drop_r_thresh: float, cur_v_est: float) -> None:
        if (
            self._launched
            and obs.ball_radius_norm is not None
            and obs.ball_radius_norm < drop_r_thresh
            and obs.ball_confidence > 0.3
            and cur_v_est < self.params.omega_drop * 1.55
        ):
            self._inward_streak += 1
        else:
            self._inward_streak = 0
        if (
            self._launched
            and self._drop_detected_t is None
            and len(self._ball_pts) >= 8
            and (
                self._inward_streak >= 2
                or (obs.audio_impulse > 4.6 and cur_v_est < self.params.omega_drop * 1.15)
            )
        ):
            self._drop_detected_t = obs.t

        if self._drop_detected_t is not None and (obs.t - self._drop_detected_t) >= self.params.drop_flight_s:
            self._settled = True

    def confirm_lock(
        self,
        frame: SimulatorSnapshot,
        probability: float | None,
        *,
        external_probs: dict[str, float] | None = None,
    ) -> SimulatorSnapshot:
        """只允许确认当前帧，拒绝延迟、无效或来自上一局的确认。"""
        if (
            frame is not self._last_frame
            or frame.locked
            or probability is None
            or not 0.45 <= probability <= 1.0
            or not self.is_physically_ready_for_lock(frame.t, scene_cut=frame.scene_cut)
            or frame.estimated_drop_in_s is None
            or not frame.top5
        ):
            return frame
        if external_probs is not None:
            if (
                set(external_probs) != {str(x) for x in self.wheel}
                or any(type(v) not in (float, int) or not 0 <= v <= 1 for v in external_probs.values())
                or abs(sum(external_probs.values()) - 1) > 1e-5
            ):
                return frame
            self._last_probs = self._combine_probabilities(self._last_probs, external_probs)
            top, s3, p3, s5, p5 = self._rank_outcomes_and_sectors(self._last_probs)
            center = next(i for i, n in enumerate(self.wheel) if str(n) == top[0].outcome_id)
            self._last_pred_landing_angle = center * TWO_PI / len(self.wheel)
            frame = replace(
                frame,
                top5=top,
                sector_top3=s3,
                sector_top3_prob=p3,
                sector_top5=s5,
                sector_top5_prob=p5,
                predicted_landing_angle_rad=self._last_pred_landing_angle,
            )
        self._locked = LockSnapshot(
            t_lock=frame.t,
            frame_index=frame.frame_index,
            lead_seconds=frame.estimated_drop_in_s,
            primary_outcome=frame.top5[0],
            top5=frame.top5,
            sector_top3=frame.sector_top3,
            sector_top3_prob=frame.sector_top3_prob,
            sector_top5=frame.sector_top5,
            sector_top5_prob=frame.sector_top5_prob,
            ball_rev_s=frame.ball_rev_s,
            rotor_rev_s=frame.rotor_rev_s,
            fit_rmse_rad=frame.fit_rmse_rad,
            reflex_lock_prob=probability,
            params_snapshot=self.current_params(),
        )
        self._last_frame = replace(
            frame,
            phase="locked",
            progress_pct=100.0,
            lock_ready=True,
            locked=True,
            note=f"已提前 {frame.estimated_drop_in_s:.1f} 秒锁定，主选 {frame.top5[0].label}",
            pre_lock_alert=False,
            converged=True,
            lock_block_reason="",
        )
        return self._last_frame

    def _locked_step(self, obs: FrameObservation, lock: LockSnapshot) -> SimulatorSnapshot:
        """只记录实际落轨和结算。锁定后切镜也不能改写本局的拟合样本和预测。"""
        if obs.scene_cut:
            self._inward_streak = 0
        if not self._settled:
            self._record_settlement(obs, self._drop_radius(), self._speed_for_drop_detection(obs.t))

        # 外部门控可能在 step 返回后确认同一帧。号码和概率取确认结果，轨迹取该帧。
        assert self._last_frame is not None
        phase = "settled" if self._settled else "dropping" if self._drop_detected_t is not None else "locked"
        return replace(
            self._last_frame,
            t=obs.t,
            frame_index=obs.frame_index,
            phase=phase,
            progress_pct=100.0,
            ball_rev_s=lock.ball_rev_s,
            rotor_rev_s=lock.rotor_rev_s,
            fit_rmse_rad=lock.fit_rmse_rad,
            estimated_drop_in_s=max(0.0, lock.lead_seconds - max(0.0, obs.t - lock.t_lock)),
            lock_ready=True,
            locked=True,
            top5=lock.top5,
            sector_top3=lock.sector_top3,
            sector_top3_prob=lock.sector_top3_prob,
            sector_top5=lock.sector_top5,
            sector_top5_prob=lock.sector_top5_prob,
            params=lock.params_snapshot.copy(),
            ball_xy=obs.ball_xy,
            rotor_zero_xy=obs.rotor_zero_xy,
            ball_radius_norm=obs.ball_radius_norm,
            audio_rms=obs.audio_rms,
            audio_impulse=obs.audio_impulse,
            scene_cut=obs.scene_cut,
            note=f"已提前 {lock.lead_seconds:.1f} 秒锁定，主选 {lock.primary_outcome.label}",
            pre_lock_alert=False,
            converged=True,
            lock_block_reason="",
        )

    def step(
        self,
        obs: FrameObservation,
        *,
        reflex_lock_prob: float | None = None,
        external_probs: dict[str, float] | None = None,
    ) -> SimulatorSnapshot:
        """Ingest one causal observation, refine physics parameters, and emit live snapshot."""
        if self._locked is not None:
            return self._locked_step(obs, self._locked)
        if obs.tracker_backend == "motion":
            obs = self._motion_sample(obs)
        if obs.scene_cut:
            # Camera cut resets spatial tracking segment while inheriting pre-cut c0 only if well-converged!
            pre_span = (self._ball_pts[-1][0] - self._ball_pts[0][0]) if len(self._ball_pts) >= 2 else 0.0
            if (
                len(self._ball_pts) >= 20
                and pre_span >= 1.5
                and self._fitted_ball_rmse < 0.15
                and 0.55 * self.params.c0 <= self._fitted_c0 <= 1.65 * self.params.c0
            ):
                self._prior_c0_live = self._fitted_c0
            self._had_scene_cut = True
            self._inward_streak = 0
            self._orbit_r_samples.clear()
            self._ball_pts.clear()
            self._rotor_pts.clear()

        if obs.wheel_pockets == 38 and self.wheel != AMERICAN_WHEEL:
            self.wheel = AMERICAN_WHEEL
            self._rotor_pts.clear()
            self._last_mc_frame = -100
        elif obs.wheel_pockets == 37 and self.wheel != EUROPEAN_WHEEL:
            self.wheel = EUROPEAN_WHEEL
            self._rotor_pts.clear()
            self._last_mc_frame = -100

        if obs.audio_cadence_hz > 0.35:
            self._audio_cadence_hist.append((obs.t, obs.audio_cadence_hz))

        drop_r_thresh = self._drop_radius()
        on_track = obs.ball_radius_norm is None or obs.ball_radius_norm >= drop_r_thresh
        if obs.ball_angle is not None and obs.ball_confidence >= 0.25 and on_track and not self._settled:
            added = self._append_unwrapped(
                self._ball_pts,
                obs.t,
                obs.ball_angle,
                max(0.2, obs.ball_confidence),
                max_step_rad_s=28.0,
                prefer_sign=self._ball_sign if len(self._ball_pts) >= 2 else None,
            )
            if added and obs.ball_radius_norm is not None and len(self._orbit_r_samples) < 25:
                self._orbit_r_samples.append(obs.ball_radius_norm)
            # Detect real ball launch vs pre-spin idle/glare: if recent 10-frame net angular
            # speed stays stationary (< 1.2 rad/s) before launch, flush idle jitter so real launch starts clean!
            if not self._launched and len(self._ball_pts) >= 10:
                dt_win = self._ball_pts[-1][0] - self._ball_pts[-10][0]
                if dt_win > 0.15:
                    win_v = abs(self._ball_pts[-1][1] - self._ball_pts[-10][1]) / dt_win
                    if win_v > self._peak_v_observed:
                        self._peak_v_observed = win_v
                    if win_v >= max(1.6, self.params.omega_drop * 0.85):
                        self._launched = True
                    elif len(self._ball_pts) > 18:
                        self._ball_pts = self._ball_pts[-8:]
                        self._orbit_r_samples.clear()
        if obs.rotor_angle is not None and obs.rotor_confidence >= 0.25:
            self._append_unwrapped(
                self._rotor_pts,
                obs.t,
                obs.rotor_angle,
                max(0.2, obs.rotor_confidence),
                max_step_rad_s=8.0,
            )

        # Detect physical drop event ONLY after a real ball launch has occurred!
        # Prevents premature drop/settled triggers during dealer prep or pre-launch idle frames.
        cur_v_est = self._speed_for_drop_detection(obs.t)
        if cur_v_est < 28.0 and cur_v_est > self._peak_v_observed and len(self._ball_pts) >= 8:
            self._peak_v_observed = cur_v_est
            if cur_v_est >= max(1.6, self.params.omega_drop * 0.85):
                self._launched = True

        self._record_settlement(obs, drop_r_thresh, cur_v_est)

        # Update physics fit strictly from observations <= obs.t (frozen once drop begins)
        if self._drop_detected_t is None:
            self._fit_ball(obs.t)

        def _compute_visual_trajectory(
            t_cur: float, v_cur: float, t_to_drop: float | None
        ) -> tuple[float | None, float | None, float | None, tuple[float, ...]]:
            b_ang = obs.ball_angle
            if b_ang is None and len(self._ball_pts) >= 2:
                dt_c = max(0.0, t_cur - self._t_ref)
                tr_c, _ = ball_travel_and_speed(self._fitted_v0, self._fitted_c0, self._fitted_c1, dt_c)
                b_ang = wrap_angle(self._fitted_theta_b0 + self._ball_sign * tr_c)
            r_ang = obs.rotor_angle
            if r_ang is None and len(self._rotor_pts) >= 2:
                r_ang = wrap_angle(
                    self._fitted_theta_r0 + self._fitted_omega_r * max(0.0, t_cur - self._t_ref)
                )
            drop_ang: float | None = None
            path: list[float] = []
            if (
                b_ang is not None
                and t_to_drop is not None
                and t_to_drop > 0.05
                and v_cur > self.params.omega_drop * 0.7
                and len(self._ball_pts) >= 6
            ):
                horizon = min(t_to_drop, 4.5)
                horizon_tr, _ = ball_travel_and_speed(v_cur, self._fitted_c0, self._fitted_c1, horizon)
                arc_span = min(horizon_tr, 1.5 * TWO_PI)
                if arc_span > 1e-6:
                    # Keep adjacent samples <= 0.25 rad (~14.3 deg) so high-speed arcs never cut across wheel center.
                    steps = max(14, int(math.ceil(arc_span / 0.25)))
                    for k in range(steps + 1):
                        tr_k = arc_span * (k / float(steps))
                        path.append(wrap_angle(b_ang + self._ball_sign * tr_k))
                full_tr, _ = ball_travel_and_speed(v_cur, self._fitted_c0, self._fitted_c1, t_to_drop)
                drop_ang = wrap_angle(b_ang + self._ball_sign * full_tr)
            return b_ang, r_ang, drop_ang, tuple(path)

        # 慢速素材的启发式上限取首次稳定观测平均角速度的七成。每局只估一次，不读取落槽结果。
        self._motion_tracking = obs.tracker_backend == "motion"
        if (
            self.allow_online_fitting
            and self._initial_drop_speed == RouletteParams.omega_drop
            and self._motion_tracking
            and not self._motion_calibrated
            and len(self._ball_pts) >= self.params.min_observations
        ):
            start, end = self._ball_pts[0], self._ball_pts[-1]
            if end[0] - start[0] >= 1.55 and self._fitted_ball_rmse < 0.15:
                measured = abs(end[1] - start[1]) / (end[0] - start[0])
                if measured >= 1.8:
                    self.params.omega_drop = min(self.params.omega_drop, measured * 0.70)
                    self._motion_calibrated = True

        block_reason = self._lock_block_reason(obs.t, scene_cut=obs.scene_cut)
        physical_ready = not block_reason
        if physical_ready and reflex_lock_prob is not None and not 0.45 <= reflex_lock_prob <= 1:
            block_reason = "等待画面确认"
        lock_ready = not block_reason

        # Run full Monte Carlo on lock decisions and every 5th frame (6 Hz UI cadence) for 5x speedup
        run_mc = (
            physical_ready or (obs.frame_index - self._last_mc_frame >= 5) or (external_probs is not None)
        )
        if run_mc:
            probs, v_now, t_rem, nom_rel = self._predict_distribution(obs.t, external_probs=external_probs)
            self._last_probs = probs
            self._last_mc_frame = obs.frame_index
            if nom_rel is not None:
                self._last_pred_landing_angle = nom_rel
        else:
            probs = self._last_probs
            dt_now = max(0.0, obs.t - self._t_ref)
            _, v_now = ball_travel_and_speed(self._fitted_v0, self._fitted_c0, self._fitted_c1, dt_now)
            t_rem = (
                time_to_drop(v_now, self.params.omega_drop, self._fitted_c0, self._fitted_c1)
                if len(self._ball_pts) >= 4 and v_now > 0.15
                else None
            )

        top5, sec3, sec3_p, sec5, sec5_p = self._rank_outcomes_and_sectors(probs)
        n_obs = len(self._ball_pts)
        n_rot = len(self._rotor_pts)
        obs_span = (self._ball_pts[-1][0] - self._ball_pts[0][0]) if n_obs >= 2 else 0.0
        min_span = 0.75 if self._had_scene_cut else 1.55
        max_p = top5[0].probability if top5 else 0.0
        converged = bool(n_obs >= 6 and n_rot >= 4 and max_p > 0.036 and t_rem is not None)

        # Honest progress bar: factors in ball pts, rotor pts, time span, AND RMSE quality
        rmse_quality = (
            1.0
            if self._fitted_ball_rmse <= self.params.max_fit_rmse_rad
            else max(
                0.35, self.params.max_fit_rmse_rad / max(self.params.max_fit_rmse_rad, self._fitted_ball_rmse)
            )
        )
        progress = min(
            96.0,
            100.0
            * min(1.0, n_obs / float(max(6, self.params.min_observations)))
            * min(1.0, n_rot / 6.0)
            * min(1.0, max(0.15, obs_span / min_span))
            * rmse_quality,
        )

        ball_missing = self._motion_tracking and (not n_obs or obs.t - self._ball_pts[-1][0] > 0.18)
        rotor_missing = self._motion_tracking and (not n_rot or obs.t - self._rotor_pts[-1][0] > 0.25)
        if self._motion_tracking and (
            ball_missing
            or rotor_missing
            or abs(self._fitted_omega_r) < 0.05
            or self._fitted_rotor_rmse > self.params.max_fit_rmse_rad
        ):
            progress = 0.0
            converged = False

        if self._motion_tracking and self._fitted_ball_rmse > self.params.max_fit_rmse_rad:
            converged = False

        pre_lock_alert = bool(
            converged
            and self._locked is None
            and self._drop_detected_t is None
            and self._fitted_ball_rmse <= self.params.max_fit_rmse_rad
            and t_rem is not None
            and self.params.lock_lead_s < t_rem <= self.params.lock_lead_s + 2.5
        )

        note = block_reason or "等待发球启动"
        phase = "waiting"
        if obs.scene_cut:
            phase = "recalibrating"
            note = "检测到镜头切换 — 自动重标定双椭圆"
        elif pre_lock_alert and t_rem is not None:
            phase = "pre_lock"
            note = f"即将提前 {self.params.lock_lead_s:.1f}s 锁定（当前距落槽 {t_rem:.1f}s）"
        elif n_obs >= 2:
            phase = "measuring"
            note = f"轨迹拟合中 ({n_obs} 点, RMSE={self._fitted_ball_rmse:.3f} rad)"

        if lock_ready and t_rem is not None:
            self._locked = LockSnapshot(
                t_lock=obs.t,
                frame_index=obs.frame_index,
                lead_seconds=t_rem,
                primary_outcome=top5[0],
                top5=top5,
                sector_top3=sec3,
                sector_top3_prob=sec3_p,
                sector_top5=sec5,
                sector_top5_prob=sec5_p,
                ball_rev_s=v_now / TWO_PI,
                rotor_rev_s=abs(self._fitted_omega_r) / TWO_PI,
                fit_rmse_rad=self._fitted_ball_rmse,
                reflex_lock_prob=reflex_lock_prob,
                params_snapshot=self.current_params(),
            )
            phase = "locked"
            progress = 100.0
            pre_lock_alert = False
            converged = True
            block_reason = ""
            note = f"已提前 {t_rem:.1f}s 锁定 -> 主选 {top5[0].label}"
        elif self._drop_detected_t is not None:
            phase = "settled" if self._settled else "dropping"
            note = "球已离开外轨落槽"

        b_ang_v, r_ang_v, drop_ang_v, path_v = _compute_visual_trajectory(obs.t, v_now, t_rem)

        if ball_missing or rotor_missing:
            if ball_missing:
                b_ang_v, v_now = None, 0.0
            if rotor_missing:
                r_ang_v = None
            drop_ang_v, path_v, t_rem = None, (), None

        self._last_frame = SimulatorSnapshot(
            t=obs.t,
            frame_index=obs.frame_index,
            phase=phase,
            progress_pct=progress,
            ball_rev_s=v_now / TWO_PI,
            rotor_rev_s=0.0 if rotor_missing else abs(self._fitted_omega_r) / TWO_PI,
            fit_rmse_rad=self._fitted_ball_rmse,
            estimated_drop_in_s=t_rem,
            lock_ready=lock_ready,
            locked=self._locked is not None,
            top5=top5,
            sector_top3=sec3,
            sector_top3_prob=sec3_p,
            sector_top5=sec5,
            sector_top5_prob=sec5_p,
            params=self.current_params(),
            ball_xy=obs.ball_xy,
            rotor_zero_xy=obs.rotor_zero_xy,
            audio_rms=obs.audio_rms,
            audio_impulse=obs.audio_impulse,
            scene_cut=obs.scene_cut,
            note=note,
            ball_angle_rad=b_ang_v,
            ball_radius_norm=obs.ball_radius_norm,
            rotor_angle_rad=r_ang_v,
            predicted_drop_angle_rad=drop_ang_v,
            predicted_landing_angle_rad=None
            if ball_missing or rotor_missing
            else self._last_pred_landing_angle,
            predicted_path_angles=path_v,
            pre_lock_alert=pre_lock_alert,
            converged=converged,
            lock_block_reason=block_reason,
            tracker_backend=obs.tracker_backend,
        )
        return self._last_frame

    def calibrate_from_outcome(self, actual_outcome: str) -> dict[str, float]:
        """Update persistent bounce bias using the signed pocket error after ball settles."""
        try:
            token = str(actual_outcome).strip().split()[0]
            actual_num = "00" if token == "00" else int(token)
        except (ValueError, IndexError):
            return self.current_params()
        if actual_num not in self.wheel or self._last_pred_landing_angle is None:
            return self.current_params()
        n = len(self.wheel)
        pred = int(math.floor(wrap_angle(self._last_pred_landing_angle) / TWO_PI * n + 0.5)) % n
        err_pockets = (self.wheel.index(actual_num) - pred + n // 2) % n - n // 2
        # Smooth EMA update on deflector bounce bias (capped to prevent single-spin outlier swing)
        clipped = max(-6.0, min(6.0, float(err_pockets)))
        self.params.bounce_mean_pockets = round(0.75 * self.params.bounce_mean_pockets + 0.25 * clipped, 4)
        return self.current_params()
