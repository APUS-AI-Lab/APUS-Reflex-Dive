"""独立观察发球，已锁定的模拟器不再接收本局后续观测。"""

from collections import deque
from math import pi

from .base import FrameObservation, LockSnapshot
from .view_normalizer import angle_diff


class SpinBoundary:
    """用外轨运动的中断和新发球区分相邻两局。"""

    def __init__(self) -> None:
        self.samples: deque[tuple[float, float]] = deque(maxlen=24)
        self.last_orbit: float | None = None
        self.last_speed = 0.0
        self.since: float | None = None
        self.quiet = False
        self.reversed_since: float | None = None

    def interrupt(self, t: float) -> None:
        # 缓冲或调整窗口不能单独证明小球落下。
        self.samples.clear()
        self.reversed_since = None
        if self.last_orbit is not None and not self.quiet:
            self.last_orbit = t

    @staticmethod
    def _visible(obs: FrameObservation) -> bool:
        return not (
            obs.ball_angle is None
            or obs.ball_confidence < 0.32
            or obs.ball_radius_norm is None
            or not 0.76 <= obs.ball_radius_norm <= 1.26
        )

    def _outer_speed(self, obs: FrameObservation) -> float | None:
        if not self._visible(obs):
            return None
        t = obs.t
        points = self.samples
        if points and (t <= points[-1][0] or t - points[-1][0] > 0.28):
            points.clear()
        while points and t - points[0][0] > 0.60:
            points.popleft()
        a = obs.ball_angle
        if points:
            dt = t - points[-1][0]
            diff = angle_diff(a, points[-1][1])
            if abs(diff) > 22 * dt + 0.12:
                points.clear()
            else:
                a = points[-1][1] + diff
        points.append((t, a))
        span = t - points[0][0]
        if len(points) < 5 or span < 0.30:
            return None
        speed = (a - points[0][1]) / span
        # 静止反光、来回跳动的亮点和大角度错配均不构成发球。
        if not 1.4 <= abs(speed) <= 6 * pi:
            return None
        if any(abs(a - speed * (t - ts) - theta) > 0.28 for ts, theta in points):
            return None
        return speed

    def observe(self, obs: FrameObservation, lock: LockSnapshot | None) -> bool:
        t = obs.t
        if obs.scene_cut:
            self.interrupt(t)
            return False
        speed = self._outer_speed(obs)
        if self.last_orbit is not None and t - self.last_orbit >= 1.65:
            self.quiet = True
        # 短暂丢帧会使连续测速失败，期间可见的外轨球点仍然能证明上一局尚未结束。
        if self.last_orbit is not None and self._visible(obs):
            self.last_orbit = t
        if speed is None:
            return False
        if self.since is None:
            self.since = t
        eligible = t - lock.t_lock >= max(2.5, lock.lead_seconds + 0.75) if lock else t - self.since >= 4
        reversed_motion = speed * self.last_speed < 0 and abs(speed) >= 2.6
        if reversed_motion and eligible:
            if self.reversed_since is None:
                self.reversed_since = t
        else:
            self.reversed_since = None
        reversal = self.reversed_since is not None and t - self.reversed_since >= 0.28
        # 旧球消失后，新球在椭圆远侧的视角速度可能低于近侧。
        # 额外要求至少半秒同向运动，避免把短暂反光判为慢速发球。
        long_orbit = t - self.samples[0][0] >= 0.48 and abs(speed) >= 2.0
        if eligible and (reversal or self.quiet and (long_orbit or abs(speed) >= 2.6)):
            self.quiet = False
            self.reversed_since = None
            self.last_orbit, self.last_speed, self.since = t, speed, t
            return True
        if self.reversed_since is None:
            self.last_speed = speed
        if not eligible or abs(speed) >= 2.6:
            self.quiet = False
        self.last_orbit = t
        return False
