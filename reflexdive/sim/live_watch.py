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
from collections.abc import Callable
from typing import Any

from PIL import Image

from ..client.reflex import ReflexClient
from ..mac.overlay import notify_macos
from ..mac.stream import WindowStream
from ..types import WindowInfo
from .base import FrameObservation, LockSnapshot, SimulatorSnapshot, WorldSimulator
from .coreml_detector import RouletteObjectDetector, get_shared_coreml_detector
from .pipeline import _annotate_keyframe, _encode_preview_jpg
from .roulette import RouletteParams, RouletteSimulator
from .video_io import AudioFrameFeatures, analyze_audio_track
from .view_normalizer import DualEllipseGeometry, RouletteFrameTracker, ViewNormalizer
from .vision_tracker import UniversalTrajectorySimulator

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
        fps: int = 24,
        capture_audio: bool = True,
        crop_box: tuple[float, float, float, float] | None = None,
        notify_on_lock: bool = False,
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
        self.normalizer = normalizer if normalizer is not None else ViewNormalizer()
        self.reflex_client = reflex_client
        self.use_reflex = bool(use_reflex and reflex_client is not None)
        self.fps = max(10, min(60, int(fps)))
        self.capture_audio = bool(capture_audio)
        self.crop_box = crop_box
        self.notify_on_lock = notify_on_lock
        self.tracker_mode = tracker_mode.strip().lower()
        self.detector = detector
        self.coreml_model_path = coreml_model_path
        self._frame_source = frame_source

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
        self._latest_preview: str = ""
        self._history: list[dict[str, Any]] = []
        self._frames_processed = 0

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

            while not self._stop_evt.is_set():
                if self._frame_source is not None:
                    sample = self._frame_source()
                    if sample is None:
                        break
                    t_rel, raw_img, pcm, rate = sample
                else:
                    assert stream is not None
                    sf = stream.read(after_seq=seq, timeout=0.25, ordered=False)
                    seq = sf.seq
                    if t_start is None:
                        t_start = sf.captured_at
                    t_rel = max(0.0, sf.captured_at - t_start)
                    raw_img = sf.frame.image
                    pcm, rate = stream.recent_audio_pcm(max_seconds=2.5)

                img = self._crop(raw_img)
                afeat = AudioFrameFeatures()
                if pcm and rate > 0:
                    dur_a = (len(pcm) // 2) / float(rate)
                    feats = analyze_audio_track(pcm, rate, [max(0.02, dur_a)])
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
                        elif self.tracker_mode != "classic":
                            active_det = (
                                self.detector
                                if (self.detector is not None and self.detector.available)
                                else get_shared_coreml_detector(self.coreml_model_path)
                            )
                            if active_det is None and self.tracker_mode == "auto":
                                use_vision = True
                        tracker = RouletteFrameTracker(geom, detector=active_det, use_vision=use_vision)
                        with self._lock:
                            self._geometry = geom
                    now_m = time.monotonic()
                    if now_m - last_preview_at >= 0.25:
                        with self._lock:
                            self._latest_preview = _encode_preview_jpg(img)
                            self._frames_processed = frame_idx
                        last_preview_at = now_m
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

                obs: FrameObservation = tracker.observe_frame(t_rel, frame_idx, img, audio=afeat)
                geom = tracker.geometry
                if obs.scene_cut:
                    recal_active = True
                    recal_buf = [img]
                    snap = self.simulator.step(obs)
                else:
                    snap = self.simulator.step(obs)

                locked = self.simulator.locked_snapshot()
                if locked is not None and notified_spin < self._spin_count:
                    notified_spin = self._spin_count
                    entry = {
                        "spin": self._spin_count,
                        "t_lock": round(locked.t_lock, 2),
                        "lead_seconds": round(locked.lead_seconds, 2),
                        "primary": locked.primary_outcome.label,
                        "top5": [o.to_dict() for o in locked.top5],
                        "sector_top3": list(locked.sector_top3),
                    }
                    with self._lock:
                        self._latest_lock = locked
                        self._history.insert(0, entry)
                        self._history = self._history[:20]
                    if self.notify_on_lock:
                        top3_txt = " · ".join(locked.sector_top3)
                        notify_macos(
                            f"APUS Prediction Locked ({locked.lead_seconds:.1f}s)",
                            f"Primary: {locked.primary_outcome.label} | Sector: {top3_txt}",
                        )

                # Auto-reset for continuous multi-spin YouTube playlists after settled hold
                if snap.phase == "settled":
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
                else:
                    settled_since = None

                now_m = time.monotonic()
                preview_url = None
                if (now_m - last_preview_at >= 0.18 or locked is not None) and geom is not None:
                    preview_url = _encode_preview_jpg(_annotate_keyframe(img, geom, snap))
                    last_preview_at = now_m

                with self._lock:
                    self._latest_snap = snap
                    self._frames_processed = frame_idx + 1
                    if preview_url:
                        self._latest_preview = preview_url
                frame_idx += 1
        except Exception as exc:
            with self._lock:
                self._error = f"{type(exc).__name__}: {exc}"
        finally:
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
                "window": {
                    "window_id": self.window.window_id,
                    "app_name": self.window.app_name,
                    "title": self.window.title,
                    "label": self.window.display_label,
                },
                "spin_count": self._spin_count,
                "frames_processed": self._frames_processed,
                "geometry": self._geometry.to_dict() if self._geometry else None,
                "snapshot": self._latest_snap.to_dict() if self._latest_snap else None,
                "locked_prediction": self._latest_lock.to_dict() if self._latest_lock else None,
                "preview": self._latest_preview,
                "history": list(self._history),
            }
