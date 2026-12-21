"""Fit simulator parameters to pre-enforcement observations and predict post-enforcement speeds.

Calibration is an exhaustive grid search: every combination of candidate
parameter values is simulated for every pre-enforcement (month, time_period)
and scored by RMSE against observed corridor speed. Grid search is used
because simulator runs are the cost driver and the parameter set is small;
the objective needs no gradients.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from statistics import fmean
from typing import Mapping, Sequence

from citylab.adapters.base import SimulatorAdapter, SimulatorError, SimulatorUnavailableError
from citylab.data.loader import CorridorDataset, Phase
from citylab.scenario import Scenario

Key = tuple[str, str]  # (month, time_period)


@dataclass(frozen=True)
class CalibrationResult:
    params: dict[str, float]
    rmse_mph: float
    n_targets: int
    n_candidates: int
    n_failed_candidates: int
    simulated_mph: dict[Key, float] = field(default_factory=dict)
    observed_mph: dict[Key, float] = field(default_factory=dict)


def build_scenarios(ds: CorridorDataset, phase: Phase) -> dict[Key, Scenario]:
    """One scenario per observed (month, time_period) in ``phase``."""
    return {
        key: Scenario(
            corridor_id=ds.corridor.corridor_id,
            label=f"{phase.value}:{key[0]}:{key[1]}",
            inputs=ds.inputs_for(*key),
        )
        for key in ds.corridor_speeds(phase)
    }


def simulate(
    adapter: SimulatorAdapter,
    scenarios: Mapping[Key, Scenario],
    params: Mapping[str, float],
    seeds: Sequence[int] = (0,),
) -> dict[Key, float]:
    """Mean simulated bus speed per scenario, averaged over ``seeds``."""
    out: dict[Key, float] = {}
    for key, sc in scenarios.items():
        speeds = [
            adapter.run(Scenario(sc.corridor_id, sc.label, sc.inputs, seed=s), params).mean_bus_speed_mph
            for s in seeds
        ]
        out[key] = fmean(speeds)
    return out


def rmse(predicted: Mapping[Key, float], observed: Mapping[Key, float]) -> float:
    if set(predicted) != set(observed):
        raise ValueError("predicted and observed keys differ")
    if not observed:
        raise ValueError("no values to compare")
    return math.sqrt(fmean((predicted[k] - observed[k]) ** 2 for k in observed))


def calibrate(
    adapter: SimulatorAdapter,
    ds: CorridorDataset,
    space: Mapping[str, Sequence[float]],
    seeds: Sequence[int] = (0,),
) -> CalibrationResult:
    """Pick the parameter combination with lowest RMSE on pre-enforcement data.

    Only PRE observations are used. Ties go to the first combination in grid
    order. Combinations for which the simulator fails are skipped and counted;
    an unavailable simulator is raised immediately.
    """
    if not adapter.is_available():
        raise SimulatorUnavailableError(f"simulator {adapter.name!r} is not available")
    if not space or any(len(v) == 0 for v in space.values()):
        raise ValueError("parameter space must name at least one parameter, each with candidates")
    observed = ds.corridor_speeds(Phase.PRE)
    scenarios = build_scenarios(ds, Phase.PRE)
    names = list(space)
    best: tuple[float, dict[str, float], dict[Key, float]] | None = None
    n_candidates = n_failed = 0
    for combo in itertools.product(*(space[n] for n in names)):
        n_candidates += 1
        params = dict(zip(names, map(float, combo)))
        try:
            sim = simulate(adapter, scenarios, params, seeds)
        except SimulatorUnavailableError:
            raise
        except SimulatorError:
            n_failed += 1
            continue
        score = rmse(sim, observed)
        if best is None or score < best[0]:
            best = (score, params, sim)
    if best is None:
        raise SimulatorError(f"all {n_candidates} parameter combinations failed to simulate")
    return CalibrationResult(
        params=best[1],
        rmse_mph=best[0],
        n_targets=len(observed),
        n_candidates=n_candidates,
        n_failed_candidates=n_failed,
        simulated_mph=best[2],
        observed_mph=observed,
    )


def predict(
    adapter: SimulatorAdapter,
    ds: CorridorDataset,
    params: Mapping[str, float],
    phase: Phase = Phase.POST,
    seeds: Sequence[int] = (0,),
) -> dict[Key, float]:
    """Simulate ``phase`` with fixed (calibrated) parameters.

    Only the scenario inputs change between phases; post-period speed
    observations are never read here.
    """
    return simulate(adapter, build_scenarios(ds, phase), params, seeds)
