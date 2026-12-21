"""Simulator-independent description of one simulation run."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

# Scenario input names shared by the data files, calibration, and adapters.
OBSTRUCTION_INPUT = "bus_lane_violations_per_hour"
"""Corridor-wide bus-lane obstruction events per hour."""

DWELL_INPUT = "bus_dwell_s"
"""Mean bus dwell time per stop, in seconds."""

BACKGROUND_INPUT = "background_veh_per_hour"
"""General traffic volume on the modeled street, vehicles per hour."""

CROSS_STREET_INPUT = "cross_street_veh_per_hour"
"""General traffic volume on each modeled cross street, vehicles per hour."""

DWELL_INDEX_INPUT = "dwell_index"
"""Multiplier on dwell time for the month and period (e.g. boardings per trip
relative to the window mean). Default 1."""

LOADING_RATE_INPUT = "loading_events_per_hour"
"""Use of a proposed curb or loading site: vehicle arrivals per hour (all sites)."""

LOADING_DURATION_INPUT = "loading_duration_s"
"""How long each loading vehicle stands at a proposed site, in seconds."""

HEADWAY_INPUT = "bus_headway_s"
"""Observed mean headway of the modeled bus routes combined, in seconds."""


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
