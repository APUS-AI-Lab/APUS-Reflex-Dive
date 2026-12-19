"""Pluggable scene simulator interfaces and causal prediction data contracts."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class FrameObservation:
    """Strictly causal per-frame multimodal observation extracted at timestamp `t`."""

    t: float
    frame_index: int
    ball_angle: float | None = None
    ball_radius_norm: float | None = None
    ball_confidence: float = 0.0
    rotor_angle: float | None = None
    rotor_confidence: float = 0.0
    audio_rms: float = 0.0
    audio_hf_ratio: float = 0.0
    audio_impulse: float = 0.0
    audio_cadence_hz: float = 0.0
    scene_cut: bool = False
    geom_confidence: float = 0.0
    ball_xy: tuple[float, float] | None = None
    rotor_zero_xy: tuple[float, float] | None = None
    tracker_backend: str = "classic"

    wheel_pockets: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RankedOutcome:
    """Single ranked candidate outcome with calibrated probability."""

    outcome_id: str
    label: str
    color: str
    probability: float
    sector_probability: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class LockSnapshot:
    """Immutable prediction frozen at `t_lock` before future frames are inspected."""

    t_lock: float
    frame_index: int
    lead_seconds: float
    primary_outcome: RankedOutcome
    top5: tuple[RankedOutcome, ...]
    sector_top3: tuple[str, ...]
    sector_top3_prob: float
    sector_top5: tuple[str, ...]
    sector_top5_prob: float
    ball_rev_s: float
    rotor_rev_s: float
    fit_rmse_rad: float
    reflex_lock_prob: float | None = None
    params_snapshot: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "t_lock": round(self.t_lock, 3),
            "frame_index": self.frame_index,
            "lead_seconds": round(self.lead_seconds, 2),
            "primary_outcome": self.primary_outcome.to_dict(),
            "top5": [o.to_dict() for o in self.top5],
            "sector_top3": list(self.sector_top3),
            "sector_top3_prob": round(self.sector_top3_prob, 4),
            "sector_top5": list(self.sector_top5),
            "sector_top5_prob": round(self.sector_top5_prob, 4),
            "ball_rev_s": round(self.ball_rev_s, 3),
            "rotor_rev_s": round(self.rotor_rev_s, 3),
            "fit_rmse_rad": round(self.fit_rmse_rad, 4),
            "reflex_lock_prob": round(self.reflex_lock_prob, 4)
            if self.reflex_lock_prob is not None
            else None,
            "params_snapshot": {k: round(v, 5) for k, v in self.params_snapshot.items()},
        }


@dataclass(frozen=True)
class SimulatorSnapshot:
    """Per-timestamp live state emitted by a WorldSimulator for HUD / telemetry."""

    t: float
    frame_index: int
    phase: str
    progress_pct: float
    ball_rev_s: float
    rotor_rev_s: float
    fit_rmse_rad: float
    estimated_drop_in_s: float | None
    lock_ready: bool
    locked: bool
    top5: tuple[RankedOutcome, ...]
    sector_top3: tuple[str, ...]
    sector_top3_prob: float
    sector_top5: tuple[str, ...]
    sector_top5_prob: float
    params: dict[str, float]
    ball_xy: tuple[float, float] | None = None
    rotor_zero_xy: tuple[float, float] | None = None
    tracker_backend: str = "classic"
    audio_rms: float = 0.0
    audio_impulse: float = 0.0
    scene_cut: bool = False
    note: str = ""
    ball_angle_rad: float | None = None
    ball_radius_norm: float | None = None
    rotor_angle_rad: float | None = None
    predicted_drop_angle_rad: float | None = None
    predicted_landing_angle_rad: float | None = None
    predicted_path_angles: tuple[float, ...] = ()
    pre_lock_alert: bool = False
    converged: bool = False
    lock_block_reason: str = ""
    tracker_backend: str = "classic"

    def to_dict(self) -> dict[str, Any]:
        return {
            "t": round(self.t, 3),
            "frame_index": self.frame_index,
            "phase": self.phase,
            "progress_pct": round(self.progress_pct, 1),
            "ball_rev_s": round(self.ball_rev_s, 3),
            "rotor_rev_s": round(self.rotor_rev_s, 3),
            "fit_rmse_rad": round(self.fit_rmse_rad, 4),
            "estimated_drop_in_s": round(self.estimated_drop_in_s, 2)
            if self.estimated_drop_in_s is not None
            else None,
            "lock_ready": self.lock_ready,
            "locked": self.locked,
            "top5": [o.to_dict() for o in self.top5],
            "sector_top3": list(self.sector_top3),
            "sector_top3_prob": round(self.sector_top3_prob, 4),
            "sector_top5": list(self.sector_top5),
            "sector_top5_prob": round(self.sector_top5_prob, 4),
            "params": {k: round(v, 5) for k, v in self.params.items()},
            "ball_xy": list(self.ball_xy) if self.ball_xy else None,
            "rotor_zero_xy": list(self.rotor_zero_xy) if self.rotor_zero_xy else None,
            "audio_rms": round(self.audio_rms, 4),
            "audio_impulse": round(self.audio_impulse, 3),
            "scene_cut": self.scene_cut,
            "note": self.note,
            "ball_angle_rad": round(self.ball_angle_rad, 4) if self.ball_angle_rad is not None else None,
            "ball_radius_norm": round(self.ball_radius_norm, 3)
            if self.ball_radius_norm is not None
            else None,
            "rotor_angle_rad": round(self.rotor_angle_rad, 4) if self.rotor_angle_rad is not None else None,
            "predicted_drop_angle_rad": round(self.predicted_drop_angle_rad, 4)
            if self.predicted_drop_angle_rad is not None
            else None,
            "predicted_landing_angle_rad": round(self.predicted_landing_angle_rad, 4)
            if self.predicted_landing_angle_rad is not None
            else None,
            "predicted_path_angles": [round(a, 4) for a in self.predicted_path_angles],
            "pre_lock_alert": self.pre_lock_alert,
            "converged": self.converged,
            "lock_block_reason": self.lock_block_reason,
            "tracker_backend": self.tracker_backend,
        }


@dataclass
class PredictionReport:
    """Complete serializable report for a single video prediction run."""

    scene_id: str
    source_label: str
    duration_s: float
    fps: float
    frame_count: int
    width: int
    height: int
    has_audio: bool
    geometry: dict[str, Any]
    scene_cuts: list[float]
    locked_prediction: LockSnapshot | None
    actual_outcome: str | None
    hit_top1: bool | None
    hit_top3: bool | None
    hit_top5: bool | None
    hit_sector3: bool | None
    hit_sector5: bool | None
    actual_drop_t: float | None
    actual_lead_s: float | None
    reflex_calls: list[dict[str, Any]]
    calibrated_params: dict[str, float]
    timeline: list[SimulatorSnapshot]
    elapsed_ms: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "scene_id": self.scene_id,
            "source_label": self.source_label,
            "duration_s": round(self.duration_s, 3),
            "fps": round(self.fps, 2),
            "frame_count": self.frame_count,
            "width": self.width,
            "height": self.height,
            "has_audio": self.has_audio,
            "geometry": self.geometry,
            "scene_cuts": [round(x, 3) for x in self.scene_cuts],
            "locked_prediction": self.locked_prediction.to_dict() if self.locked_prediction else None,
            "actual_outcome": self.actual_outcome,
            "hit_top1": self.hit_top1,
            "hit_top3": self.hit_top3,
            "hit_top5": self.hit_top5,
            "hit_sector3": self.hit_sector3,
            "hit_sector5": self.hit_sector5,
            "actual_drop_t": round(self.actual_drop_t, 3) if self.actual_drop_t is not None else None,
            "actual_lead_s": round(self.actual_lead_s, 2) if self.actual_lead_s is not None else None,
            "reflex_calls": self.reflex_calls,
            "calibrated_params": {k: round(v, 5) for k, v in self.calibrated_params.items()},
            "timeline": [s.to_dict() for s in self.timeline],
            "elapsed_ms": round(self.elapsed_ms, 1),
        }


class WorldSimulator(ABC):
    """Abstract plugin contract for scene-specific physics simulators.

    To add a new dynamic visual prediction scene (e.g., billiards, curling, projectile),
    implement this interface while reusing ViewNormalizer, VideoPredictionPipeline,
    APUS-Reflex gating, online telemetry, and the split-screen Studio UI.
    """

    scene_id: str = "generic"

    @abstractmethod
    def reset(self) -> None:
        """Reset transient per-clip trajectory state while keeping calibrated priors."""

    @abstractmethod
    def step(
        self,
        obs: FrameObservation,
        *,
        reflex_lock_prob: float | None = None,
        external_probs: dict[str, float] | None = None,
    ) -> SimulatorSnapshot:
        """Ingest one strictly causal frame observation and emit an updated snapshot."""

    @abstractmethod
    def locked_snapshot(self) -> LockSnapshot | None:
        """Return the immutable frozen prediction once locked, else None."""

    @abstractmethod
    def calibrate_from_outcome(self, actual_outcome: str) -> dict[str, float]:
        """Update persistent physical priors after observing the true settled outcome."""

    @abstractmethod
    def current_params(self) -> dict[str, float]:
        """Return current simulator parameters for HUD display and serialization."""
