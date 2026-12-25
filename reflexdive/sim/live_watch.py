"""Real-time YouTube / browser window video-prediction plugin powered by ScreenCaptureKit.

Watches any open macOS window (Chrome/Safari playing YouTube, QuickTime, VLC, etc.) at up to
30 fps + live window audio via `WindowStream`, auto-detects the spinning wheel inside the player
(ignoring static YouTube chrome/sidebar/comments), fits trajectory parameters causally in real
time, locks TOP-5 countdown predictions before drop, and automatically resets for continuous
multi-spin playlists.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from copy import copy, deepcopy
from time import perf_counter
from typing import Any

from PIL import Image

from ..client.reflex import ReflexClient
from ..config import load_config
from ..core.privacy import evaluate_app_policy
from ..mac.capture import list_windows
from ..mac.overlay import notify_macos
from ..mac.stream import WindowStream
from ..types import WindowInfo
from .base import FrameObservation, LockSnapshot, SimulatorSnapshot, WorldSimulator
from .browser_feed import BrowserFrameFeed
from .clip import ShotDetector
from .coreml_detector import RouletteObjectDetector, get_shared_coreml_detector
from .pipeline import VideoPredictionPipeline, _annotate_keyframe, _encode_preview_jpg
from .reflex_rank import gate_decision
from .roulette import RouletteParams, RouletteSimulator
from .spin_boundary import SpinBoundary
from .video_io import AudioFrameFeatures, analyze_audio_track
from .view_normalizer import DualEllipseGeometry, RouletteFrameTracker, ViewNormalizer
from .vision_tracker import UniversalTrajectorySimulator

# 从采集时刻计时。回执必须在预计离轨前至少 0.45 秒到达。
_GATE_MAX_AGE = 0.75

# Extensible plugin registry for future built-in world-model scene simulators.
SIMULATOR_PLUGINS: dict[str, type[WorldSimulator]] = {
    "roulette": RouletteSimulator,
    "universal_2d": UniversalTrajectorySimulator,
}


def list_simulator_plugins() -> list[dict[str, str]]:
    labels = {
        "roulette": "European Roulette Trajectory Predictor",
        "universal_2d": "Universal 2D Zero-Shot Trajectory Predictor (Scheme B)",
    }
    return [
        {
            "id": key,
            "scene_id": cls.scene_id,
            "name": labels.get(key, cls.scene_id),
        }
        for key, cls in SIMULATOR_PLUGINS.items()
    ]


class _LiveGateClient:
    """提交前复核当前窗口，并从请求中去除仅供本地分析的音频信息。"""

    def __init__(self, client: ReflexClient, check: Callable[[], None]):
        self.client = client
        self.check = check

    def ask(self, *, state, questions, images):
        self.check()
        visual = {key: value for key, value in state.items() if not key.startswith("audio")}
        return self.client.ask(state=visual, questions=questions, images=images)


class LiveWindowPredictor:
    """Real-time background watcher for a live playing browser/YouTube window."""

    def __init__(
        self,
        window: WindowInfo,
        *,
        plugin_id: str = "roulette",
        params: RouletteParams | None = None,
        normalizer: ViewNormalizer | None = None,
        reflex_client: ReflexClient | None = None,
        use_reflex: bool = False,
        rank_with_reflex: bool = False,
        fps: int = 24,
        capture_audio: bool = True,
        crop_box: tuple[float, float, float, float] | None = None,
        notify_on_lock: bool = False,
        full_view: bool = False,
        desktop_drag: bool = False,
        tracker_mode: str = "auto",
        detector: RouletteObjectDetector | None = None,
        coreml_model_path: str | None = None,
        frame_source: Callable[[], tuple[float, Image.Image, bytes, int] | None] | None = None,
    ):
        if plugin_id not in SIMULATOR_PLUGINS:
            raise ValueError(f"Unknown simulator plugin: {plugin_id!r}")
        self.window = window
        self.plugin_id = plugin_id
        self.params = params if params is not None else RouletteParams()
        self.simulator: WorldSimulator = (
            RouletteSimulator(self.params) if plugin_id == "roulette" else SIMULATOR_PLUGINS[plugin_id]()
        )
        self.normalizer = (
            normalizer if normalizer is not None else ViewNormalizer(motion=tracker_mode == "motion")
        )
        if not isinstance(use_reflex, bool):
            raise ValueError("请明确选择是否启用画面确认。")
        if type(rank_with_reflex) is not bool or (rank_with_reflex and not use_reflex):
            raise ValueError("辅助排序需要启用轮盘画面确认。")
        self.rank_with_reflex = rank_with_reflex
        self._decision = {}
        self._review = None
        self._review_spin = None
        self._rank_pool = (
            ThreadPoolExecutor(max_workers=1, thread_name_prefix="rdive-sector") if rank_with_reflex else None
        )
        if use_reflex:
            if frame_source is not None or plugin_id != "roulette" or reflex_client is None:
                raise ValueError("画面确认需要已核实的单窗采集、轮盘模型和可用的确认服务。")
            self._check_window(window)
            self._check_policy()
            # 不修改其他任务共用的客户端超时设置。
            if isinstance(reflex_client, ReflexClient) and isinstance(
                getattr(reflex_client, "timeout", None), (int, float)
            ):
                reflex_client = copy(reflex_client)
                if rank_with_reflex:
                    reflex_client.retry_transport_errors = False
                reflex_client.timeout = min(reflex_client.timeout, 2.0 if rank_with_reflex else _GATE_MAX_AGE)
        self.reflex_client = reflex_client
        self.use_reflex = use_reflex
        self._gate_status = "等待球迹稳定" if use_reflex else "仅本地分析"
        self._last_gate_t = float("-inf")
        self._gate_thread: threading.Thread | None = None
        self.fps = max(10, min(60, int(fps)))
        self.capture_audio = bool(capture_audio) and not isinstance(frame_source, BrowserFrameFeed)
        self._desktop_drag = desktop_drag
        self.crop_box = crop_box
        self.notify_on_lock = notify_on_lock
        self.full_view = full_view
        self._view_ended = False
        self._waiting_for_motion = False
        self._waiting_for_view = False
        self.tracker_mode = tracker_mode.strip().lower()
        self.detector = detector
        self.coreml_model_path = coreml_model_path
        self._frame_source = frame_source
        self.browser_feed = frame_source if isinstance(frame_source, BrowserFrameFeed) else None

        self._lock = threading.Lock()
        self._stop_evt = threading.Event()
        self._thread: threading.Thread | None = None
        self._stream: WindowStream | None = None
        self._running = False
        self._error: str | None = None
        self._spin_count = 1
        self._geometry: DualEllipseGeometry | None = None
        self._latest_snap: SimulatorSnapshot | None = None
        self._latest_lock: LockSnapshot | None = None
        self._lock_frame: SimulatorSnapshot | None = None
        self._latest_preview: str = ""
        self._preview_size: tuple[int, int] | None = None
        self._history: list[dict[str, Any]] = []
        self._frames_processed = 0
        self._locks_total = 0
        self._tracking: dict[str, int | float] = {}

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            self._stop_evt.clear()
            self._running = True
            self._error = None
        self._thread = threading.Thread(target=self._run_loop, name="rdive-sim-live", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_evt.set()
        if self.browser_feed is not None:
            self.browser_feed.close()
        stream = self._stream
        if stream is not None:
            try:
                stream.close()
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.5)
        with self._lock:
            self._running = False

    def _crop(self, img: Image.Image) -> Image.Image:
        if self.crop_box is None:
            return img
        x0, y0, x1, y1 = self.crop_box
        w, h = img.size
        return img.crop(
            (
                max(0, int(round(x0 * w))),
                max(0, int(round(y0 * h))),
                min(w, max(2, int(round(x1 * w)))),
                min(h, max(2, int(round(y1 * h)))),
            )
        )

    def _check_window(self, current: WindowInfo | None) -> None:
        # 允许同一窗口移动和缩放。换进程、换标题或切到其他应用后必须重新选择。
        if (
            current is None
            or not current.on_screen
            or current.layer
            or current.window_id <= 0
            or current.pid <= 0
            or not current.title.strip()
            or not current.app_name.strip()
            or current.window_id != self.window.window_id
            or current.pid != self.window.pid
            or current.app_name != self.window.app_name
            or current.bundle_id != self.window.bundle_id
            or current.title != self.window.title
        ):
            raise ValueError("无法确认当前播放窗口，请重新拖入。")

    def _check_policy(self) -> None:
        cfg = load_config()
        policy = evaluate_app_policy(
            self.window, cfg.privacy_policies, include_defaults=cfg.include_default_privacy_guards
        )
        if (
            not policy.capture_allowed
            or not policy.remote_allowed
            or self.window.bundle_id == "ai.apus.reflexdive"
        ):
            raise ValueError("当前隐私设置不允许发送这个窗口的画面。")

    def _check_current_source(self) -> None:
        windows = list_windows(include_untitled=False)
        self._check_window(next((w for w in windows if w.window_id == self.window.window_id), None))
        self._check_policy()

    def _ranked_step(self, obs, img, geom, captured_at):
        """后台只读发起判断时的副本。后续帧只能取消这次判断，不能修改候选。"""
        sim = self.simulator
        assert isinstance(sim, RouletteSimulator)
        pending = sim.step(obs, reflex_lock_prob=0.0)
        ready = sim.is_physically_ready_for_lock(obs.t, scene_cut=obs.scene_cut)
        visible = obs.ball_angle is not None and obs.ball_confidence >= 0.25
        job = self._review
        if job is not None:
            work, frozen, started, budget, spin, generation = job
            if (
                self._stop_evt.is_set()
                or obs.scene_cut
                or self._spin_count != spin
                or generation is not sim._rotor_pts
                or self._waiting_for_view
                or time.monotonic() >= started + budget
                or not 0 <= obs.t - frozen._last_frame.t < budget
            ):
                self._review = None
                self._gate_status = "画面已变化或判断超时，本局未锁定"
                return pending
            if not work.done():
                return pending
            self._review = None
            self._gate_status = "未收到有效落区判断，本局未锁定"
            try:
                probability, records = work.result()
            except Exception:
                return pending
            if not ready or not visible or probability is None or not records:
                return pending
            answer = records[-1]
            if not 0 <= answer.get("latency_ms", -1) < budget * 1000:
                return pending
            self._check_current_source()
            delay = time.monotonic() - started
            if not 0 <= delay < budget or self._stop_evt.is_set():
                return pending
            confirmed = gate_decision(frozen, frozen._last_frame, probability, answer)
            if not confirmed.locked or time.monotonic() >= started + budget or self._stop_evt.is_set():
                return pending
            self.simulator = frozen
            self._decision = dict(answer.get("decision", {}))
            self._decision.update(
                delay_s=round(delay, 4),
                decided_at=round(confirmed.t + delay, 3),
                lead_at_decision=round(confirmed.estimated_drop_in_s - delay, 3),
            )
            self._gate_status = (
                "模型参与了落区排序" if self._decision.get("applied") else "画面已确认，保留物理排序"
            )
            return confirmed

        if not ready or not visible or self._review_spin == self._spin_count or self._stop_evt.is_set():
            return pending
        budget = min(2.0, (pending.estimated_drop_in_s or 0.0) - 0.45)
        if not captured_at <= time.monotonic() < captured_at + budget:
            return pending
        self._check_current_source()
        frozen = deepcopy(sim)
        spin, generation = self._spin_count, sim._rotor_pts

        def check():
            self._check_current_source()
            if (
                self._stop_evt.is_set()
                or self._spin_count != spin
                or self._waiting_for_view
                or generation is not sim._rotor_pts
                or time.monotonic() >= captured_at + budget
            ):
                raise TimeoutError("画面已失效。")

        def query():
            records = []
            client = _LiveGateClient(self.reflex_client, check)
            gate = VideoPredictionPipeline(
                simulator=frozen, reflex_client=client, use_reflex=True, rank_with_reflex=True
            )
            probability = gate._query_reflex_lock_gate(img, geom, frozen._last_frame, records)
            return probability, records

        self._review_spin = spin
        self._gate_status = "正在复核落区，继续追踪"
        self._review = (self._rank_pool.submit(query), frozen, captured_at, budget, spin, generation)
        return pending

    def _gated_step(
        self, obs: FrameObservation, img: Image.Image, geom: DualEllipseGeometry, captured_at: float
    ) -> SimulatorSnapshot:
        """只有监控线程能确认当前帧。超时的后台请求只能写入自己的临时结果。"""
        sim = self.simulator
        assert isinstance(sim, RouletteSimulator)
        pending = sim.step(obs, reflex_lock_prob=0.0)
        if (
            obs.ball_angle is None
            or obs.ball_confidence < 0.25
            or not sim.is_physically_ready_for_lock(obs.t, scene_cut=obs.scene_cut)
        ):
            self._gate_status = "等待球迹稳定"
            return pending
        if obs.t - self._last_gate_t < 0.45 or self._stop_evt.is_set():
            return pending
        if self._gate_thread and self._gate_thread.is_alive():
            return pending

        budget = min(_GATE_MAX_AGE, (pending.estimated_drop_in_s or 0.0) - 0.45)
        deadline = captured_at + budget
        self._check_current_source()
        if not captured_at <= time.monotonic() < deadline:
            self._gate_status = "画面已过期，等待下一帧"
            return pending

        self._last_gate_t = obs.t
        self._gate_status = "正在确认当前画面"
        records: list[dict[str, Any]] = []
        probability = None

        def before_send() -> None:
            self._check_current_source()
            if self._stop_evt.is_set() or time.monotonic() >= deadline:
                raise TimeoutError("画面已过期。")

        def query() -> None:
            nonlocal probability
            client = _LiveGateClient(self.reflex_client, before_send)
            gate = VideoPredictionPipeline(simulator=sim, reflex_client=client, use_reflex=True)
            probability = gate._query_reflex_lock_gate(img, geom, pending, records)

        worker = threading.Thread(target=query, name="rdive-live-gate", daemon=True)
        self._gate_thread = worker
        worker.start()
        worker.join(timeout=max(0.0, deadline - time.monotonic()))
        if self._stop_evt.is_set():
            return pending
        if worker.is_alive() or time.monotonic() >= deadline:
            self._gate_status = "判断超时，等待下一帧"
            return pending
        if not records or probability is None:
            self._gate_status = "未收到有效判断，等待下一帧"
            return pending
        result = records[-1]
        if (
            result.get("phase") != "spinning_on_track"
            or result.get("t") != round(pending.t, 3)
            or not 0 <= result.get("latency_ms", -1) < budget * 1000
        ):
            self._gate_status = "当前画面不满足锁定条件"
            return pending
        self._check_current_source()
        if self._stop_evt.is_set() or time.monotonic() >= deadline:
            return pending
        confirmed = gate_decision(sim, pending, probability, result)
        if confirmed.locked:
            self._decision = dict(result.get("decision", {}))
        self._gate_status = "画面已确认" if confirmed.locked else "当前画面未通过确认"
        return confirmed

    def _run_loop(self) -> None:
        stream: WindowStream | None = None
        try:
            if self._frame_source is None:
                stream = WindowStream(
                    self.window,
                    max_edge=640,
                    fps=self.fps,
                    capture_audio=self.capture_audio,
                )
                self._stream = stream
                stream.start()

            seq = 0
            t_start: float | None = None
            calib_buf: list[Image.Image] = []
            tracker: RouletteFrameTracker | None = None
            geom: DualEllipseGeometry | None = None
            recal_buf: list[Image.Image] = []
            recal_active = False
            notified_spin = 0
            settled_since: float | None = None
            last_preview_at = 0.0
            frame_idx = 0
            shot = ShotDetector()
            updates = balls = over_budget = 0
            total_ms = peak_ms = impulse = 0.0
            first_frame = 0
            spin_start = None
            boundary = SpinBoundary() if self.plugin_id == "roulette" else None
            launch_frames: deque[tuple[float, Image.Image]] = deque(maxlen=16)
            last_size = None
            previous_t = None
            last_picture = None
            last_change = 0.0
            recovery_frames: list[Image.Image] = []
            full_view_detector = ViewNormalizer(motion=True)
            recover_window = self.browser_feed is not None or self._desktop_drag
            captured_at = 0.0

            while not self._stop_evt.is_set():
                if self._frame_source is not None:
                    sample = self._frame_source()
                    if sample is None:
                        break
                    t_rel, raw_img, pcm, rate = sample
                else:
                    assert stream is not None
                    sf = stream.read(after_seq=seq, timeout=0.25, ordered=False)
                    if self.use_reflex or self._desktop_drag:
                        self._check_window(sf.frame.window)
                    captured_at = sf.captured_at
                    seq = sf.seq
                    if t_start is None:
                        t_start = sf.captured_at
                    t_rel = max(0.0, sf.captured_at - t_start)
                    raw_img = sf.frame.image
                    if self.capture_audio:
                        pcm, rate = stream.recent_audio_pcm(max_seconds=2.5, through=sf.captured_at)
                    else:
                        pcm, rate = b"", 0

                if spin_start is None:
                    spin_start = t_rel
                resized = last_size is not None and raw_img.size != last_size
                last_size = raw_img.size
                gap = previous_t is not None and t_rel - previous_t > 1.0
                previous_t = t_rel
                restart = resized or (recover_window and gap)
                if self.full_view and self.tracker_mode == "motion" and recover_window:
                    # 某些播放器即使暂停，仍会不断交付相同的窗口截图。
                    picture = raw_img.resize((96, 72), Image.Resampling.BILINEAR).convert("L").tobytes()
                    if picture != last_picture or restart:
                        last_picture = picture
                        last_change = t_rel
                    still = t_rel - last_change >= 1.2
                    if still and boundary is not None:
                        boundary.interrupt(t_rel)
                    if still != self._waiting_for_motion:
                        restart = True
                        with self._lock:
                            self._waiting_for_motion = still
                            if self._lock_frame is None:
                                self._latest_snap = None
                                self._geometry = None
                    if still:
                        frame_idx += 1
                        with self._lock:
                            self._frames_processed = frame_idx
                        continue
                if self.full_view:
                    cut = shot.changed(raw_img)
                    if cut and not recover_window:
                        with self._lock:
                            self._view_ended = True
                        break

                    # 网页加载、报错和刷新都会造成画面突变，窗口仍然是原来的窗口。
                    if cut or restart:
                        self._review = None
                        recovery_frames.clear()
                        restart = True
                        if cut and (self._lock_frame or (geom and geom.method == "moving_pockets")):
                            with self._lock:
                                self._waiting_for_view = True
                    if self._waiting_for_view:
                        # 已经看到过全景。确认数字环重新出现后再刷新左屏，避免播放特写。
                        recovery_frames.append(self._crop(raw_img))
                        if len(recovery_frames) >= 16:
                            candidate = full_view_detector.calibrate_from_window(recovery_frames)
                            recovery_frames.clear()
                            if candidate.method == "moving_pockets":
                                with self._lock:
                                    self._waiting_for_view = False
                                restart = True
                        if self._waiting_for_view:
                            frame_idx += 1
                            with self._lock:
                                self._frames_processed = frame_idx
                                if self._lock_frame is None:
                                    self._latest_snap = None
                                    self._geometry = None
                            continue
                    # 锁定后只刷新左侧全景，尺寸变化也不会重算右侧结果。
                    if self._lock_frame is not None and boundary is None:
                        preview = _encode_preview_jpg(raw_img, max_edge=640)
                        frame_idx += 1
                        with self._lock:
                            self._preview_size = raw_img.size
                            self._latest_preview = preview
                            self._frames_processed = frame_idx
                        continue
                if restart:
                    self._last_gate_t = float("-inf")
                    launch_frames.clear()
                    if boundary is not None:
                        boundary.interrupt(t_rel)
                    # 不把中断前的轨迹、坐标或时间间隔用于新的测速。
                    tracker = None
                    geom = None
                    calib_buf.clear()
                    recal_buf.clear()
                    recal_active = False
                    last_preview_at = 0.0
                    if self._lock_frame is None:
                        self.simulator.reset()
                        with self._lock:
                            self._geometry = None
                            self._latest_snap = None
                img = self._crop(raw_img)
                afeat = AudioFrameFeatures()
                if self.capture_audio and pcm and rate > 0:
                    dur_a = (len(pcm) // 2) / float(rate)
                    feats = analyze_audio_track(pcm, rate, [dur_a])
                    if feats:
                        afeat = feats[-1]

                # Initial live calibration from first ~18 frames of the YouTube player window
                if tracker is None:
                    calib_buf.append(img)
                    if len(calib_buf) >= 16:
                        geom = self.normalizer.calibrate_from_window(calib_buf)
                        active_det = None
                        use_vision = False
                        if self.tracker_mode == "vision":
                            use_vision = True
                        elif self.tracker_mode not in ("classic", "motion"):
                            active_det = (
                                self.detector
                                if (self.detector is not None and self.detector.available)
                                else get_shared_coreml_detector(self.coreml_model_path)
                            )
                            if active_det is None and self.tracker_mode == "auto":
                                use_vision = True
                        tracker = RouletteFrameTracker(
                            geom,
                            detector=active_det,
                            use_vision=use_vision,
                            motion=self.tracker_mode == "motion",
                        )
                        if self.tracker_mode == "motion" and geom.method == "centered_fallback":
                            tracker = None
                            calib_buf.clear()
                        with self._lock:
                            self._geometry = geom
                    now_m = time.monotonic()
                    preview = None
                    if now_m - last_preview_at >= (0.05 if self.full_view else 0.25):
                        preview = _encode_preview_jpg(
                            raw_img if self.full_view else img, max_edge=640 if self.full_view else 420
                        )
                        last_preview_at = now_m
                    with self._lock:
                        if preview:
                            self._preview_size = raw_img.size if self.full_view else img.size
                            self._latest_preview = preview
                        self._frames_processed = frame_idx + 1
                    frame_idx += 1
                    continue

                if recal_active:
                    recal_buf.append(img)
                    if len(recal_buf) >= 12:
                        geom = self.normalizer.calibrate_from_window(recal_buf)
                        tracker.update_geometry(geom)
                        recal_active = False
                        recal_buf = []
                        with self._lock:
                            self._geometry = geom
                    frame_idx += 1
                    continue

                started = perf_counter()
                obs: FrameObservation = tracker.observe_frame(t_rel, frame_idx, img, audio=afeat)
                if self.use_reflex and (obs.frame_index != frame_idx or obs.t != t_rel):
                    # 不能用较早的测量解释当前截图，也不能把它当作新一局。
                    frame_idx += 1
                    with self._lock:
                        self._gate_status = "追踪画面已过期，等待下一帧"
                        self._frames_processed = frame_idx
                    continue
                geom = tracker.geometry
                if boundary is not None:
                    launch_frames.append((obs.t, img))
                if boundary is not None and boundary.observe(obs, self._latest_lock):
                    updates = balls = over_budget = 0
                    total_ms = peak_ms = impulse = 0.0
                    spin_start = t_rel
                    self.simulator.reset()
                    self._review = None
                    self._decision = {}
                    self._last_gate_t = float("-inf")
                    if self.use_reflex:
                        self._gate_status = "等待球迹稳定"
                    with self._lock:
                        self._spin_count += 1
                        self._tracking = {}
                        self._latest_lock = None
                        self._lock_frame = None
                        self._latest_snap = None
                        self._waiting_for_motion = False
                        self._frames_processed = frame_idx + 1
                    # 用新发球的原始帧重建背景与几何，禁止沿用旧球、手或高光的运动先验。
                    tracker = None
                    geom = None
                    calib_buf = [frame for ts, frame in launch_frames if ts >= boundary.samples[0][0]][-15:]
                    launch_frames.clear()
                    recal_buf.clear()
                    recal_active = False
                    frame_idx += 1
                    continue
                if obs.scene_cut:
                    recal_active = True
                    recal_buf = [img]
                # 单独观察下一次发球。本局锁定后，预览和轨迹渲染都不能触发重算。
                if self.full_view and self._lock_frame is not None:
                    snap = self._lock_frame
                elif self.rank_with_reflex and self._lock_frame is None:
                    snap = self._ranked_step(obs, img, geom, captured_at)
                elif self.use_reflex and self._lock_frame is None:
                    snap = self._gated_step(obs, img, geom, captured_at)
                else:
                    snap = self.simulator.step(obs)

                # 单独统计锁定前的更新，避免把只刷新预览的帧计入有效追踪。
                if self._lock_frame is None:
                    elapsed = 1000 * (perf_counter() - started)
                    if not updates:
                        first_frame = frame_idx
                    updates += 1
                    balls += int(obs.ball_angle is not None)
                    total_ms += elapsed
                    peak_ms = max(peak_ms, elapsed)
                    impulse = max(impulse, obs.audio_impulse)
                    over_budget += int(elapsed > 15)
                    elapsed_s = t_rel - spin_start
                    with self._lock:
                        self._tracking = {
                            "first_frame": first_frame,
                            "updates": updates,
                            "ball_points": balls,
                            "elapsed_s": round(elapsed_s, 4),
                            "effective_fps": round(updates / elapsed_s, 3) if elapsed_s > 0 else 0,
                            "mean_ms": round(total_ms / updates, 4),
                            "max_ms": round(peak_ms, 4),
                            "over_15ms": over_budget,
                            "audio_peak": round(impulse, 4),
                        }
                locked = self.simulator.locked_snapshot()
                new_lock = locked is not None and notified_spin < self._spin_count
                if new_lock:
                    notified_spin = self._spin_count
                    entry = {
                        "spin": self._spin_count,
                        "decision": self._decision.copy(),
                        "tracking": self._tracking.copy(),
                        "fit_rmse_rad": round(locked.fit_rmse_rad, 6),
                        "elevation_deg": round(geom.outer_track.tilt_deg, 2),
                        "frame_index": locked.frame_index,
                        "t_lock": round(locked.t_lock, 2),
                        "lead_seconds": round(locked.lead_seconds, 2),
                        "primary": locked.primary_outcome.label,
                        "top5": [o.to_dict() for o in locked.top5],
                        "sector_top3": list(locked.sector_top3),
                    }
                    with self._lock:
                        self._latest_lock = locked
                        self._lock_frame = snap
                        self._latest_snap = snap
                        self._locks_total += 1
                        self._history.insert(0, entry)
                        self._history = self._history[:20]
                    if self.notify_on_lock:
                        top3_txt = " · ".join(locked.sector_top3)
                        notify_macos(
                            f"APUS Prediction Locked ({locked.lead_seconds:.1f}s)",
                            f"Primary: {locked.primary_outcome.label} | Sector: {top3_txt}",
                        )

                # Auto-reset for continuous multi-spin YouTube playlists after settled hold
                if boundary is None and snap.phase == "settled" and not self.full_view:
                    if settled_since is None:
                        settled_since = t_rel
                    elif (
                        (t_rel - settled_since) >= 3.2
                        and obs.ball_radius_norm
                        and obs.ball_radius_norm >= 0.86
                    ):
                        self.simulator.reset()
                        settled_since = None
                        with self._lock:
                            self._spin_count += 1
                            self._latest_lock = None
                            self._lock_frame = None
                            self._latest_snap = None
                        frame_idx += 1
                        continue
                else:
                    settled_since = None

                now_m = time.monotonic()
                preview_url = None
                interval = 0.05 if self.full_view else 0.18
                if (now_m - last_preview_at >= interval or new_lock) and geom is not None:
                    preview_url = _encode_preview_jpg(
                        raw_img if self.full_view else _annotate_keyframe(img, geom, snap),
                        max_edge=640 if self.full_view else 420,
                    )
                    last_preview_at = now_m

                with self._lock:
                    self._latest_snap = snap
                    self._frames_processed = frame_idx + 1
                    if preview_url:
                        self._preview_size = raw_img.size if self.full_view else img.size
                        self._latest_preview = preview_url
                frame_idx += 1
        except Exception as exc:
            with self._lock:
                self._error = f"{type(exc).__name__}: {exc}"
        finally:
            if self._rank_pool is not None:
                self._rank_pool.shutdown(wait=False, cancel_futures=True)
            if self.browser_feed is not None:
                self.browser_feed.close()
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
            with self._lock:
                self._running = False

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "running": self._running,
                "error": self._error,
                "plugin_id": self.plugin_id,
                "use_reflex": self.use_reflex,
                "rank_with_reflex": self.rank_with_reflex,
                "capture_audio": self.capture_audio,
                "gate_status": self._gate_status,
                "window": {
                    "window_id": self.window.window_id,
                    "app_name": self.window.app_name,
                    "title": self.window.title,
                    "label": self.window.display_label,
                },
                "spin_count": self._spin_count,
                "locks_total": self._locks_total,
                "tracking": self._tracking.copy(),
                "preview_size": self._preview_size,
                "view_ended": self._view_ended,
                "waiting_for_view": self._waiting_for_view,
                "waiting_for_motion": self._waiting_for_motion,
                "frames_processed": self._frames_processed,
                "geometry": self._geometry.to_dict() if self._geometry else None,
                "snapshot": self._latest_snap.to_dict() if self._latest_snap else None,
                "lock_frame": self._lock_frame.to_dict() if self._lock_frame else None,
                "locked_prediction": self._latest_lock.to_dict() if self._latest_lock else None,
                "preview": self._latest_preview,
                "history": list(self._history),
            }
