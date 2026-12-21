"""Simulator-independent description of one simulation run."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping


@dataclass(frozen=True)
class Scenario:
    """Inputs for one simulation run of a corridor.

    ``inputs`` holds observed, period-specific conditions (for example a
    measured bus-lane violation rate). These are taken from data, not fitted.
    Fitted model parameters are passed to the adapter separately.
    """

    corridor_id: str
    label: str
    inputs: Mapping[str, float] = field(default_factory=dict)
    seed: int = 0


@dataclass(frozen=True)
class SimulationResult:
    """Outputs CityLab needs from a simulator run."""

    mean_bus_speed_mph: float
    n_bus_trips: int
    metadata: Mapping[str, object] = field(default_factory=dict)
