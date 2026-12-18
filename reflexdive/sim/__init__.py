"""Pluggable world-model video trajectory simulation and causal prediction package."""

from __future__ import annotations

from .base import (
    FrameObservation,
    LockSnapshot,
    PredictionReport,
    RankedOutcome,
    SimulatorSnapshot,
    WorldSimulator,
)
from .coreml_detector import (
    CoreMLRouletteDetector,
    DetectedBox,
    FrameDetections,
    get_shared_coreml_detector,
    resolve_coreml_model_path,
)
from .live_watch import SIMULATOR_PLUGINS, LiveWindowPredictor, list_simulator_plugins
from .pipeline import VideoPredictionPipeline
from .roulette import EUROPEAN_WHEEL, RouletteParams, RouletteSimulator, pocket_color
from .view_normalizer import DualEllipseGeometry, EllipseModel, RouletteFrameTracker, ViewNormalizer
from .vision_tracker import UniversalTrajectorySimulator, VisionPatchTracker

__all__ = [
    "CoreMLRouletteDetector",
    "DetectedBox",
    "DualEllipseGeometry",
    "EUROPEAN_WHEEL",
    "EllipseModel",
    "FrameDetections",
    "FrameObservation",
    "LiveWindowPredictor",
    "LockSnapshot",
    "PredictionReport",
    "RankedOutcome",
    "RouletteFrameTracker",
    "RouletteParams",
    "RouletteSimulator",
    "SIMULATOR_PLUGINS",
    "SimulatorSnapshot",
    "UniversalTrajectorySimulator",
    "VideoPredictionPipeline",
    "ViewNormalizer",
    "VisionPatchTracker",
    "WorldSimulator",
    "get_shared_coreml_detector",
    "list_simulator_plugins",
    "pocket_color",
    "resolve_coreml_model_path",
]
