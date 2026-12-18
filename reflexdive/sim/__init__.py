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
from .live_watch import SIMULATOR_PLUGINS, LiveWindowPredictor, list_simulator_plugins
from .pipeline import VideoPredictionPipeline
from .roulette import EUROPEAN_WHEEL, RouletteParams, RouletteSimulator, pocket_color
from .view_normalizer import DualEllipseGeometry, EllipseModel, RouletteFrameTracker, ViewNormalizer

__all__ = [
    "DualEllipseGeometry",
    "EUROPEAN_WHEEL",
    "EllipseModel",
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
    "VideoPredictionPipeline",
    "ViewNormalizer",
    "WorldSimulator",
    "list_simulator_plugins",
    "pocket_color",
]
