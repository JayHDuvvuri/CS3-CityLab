"""Fit simulator parameters to pre-enforcement observations and predict post-enforcement speeds.

Calibration is an exhaustive grid search: every combination of candidate
parameter values is simulated for every pre-enforcement (month, time_period)
and scored by RMSE against observed corridor speed. Grid search is used
because simulator runs are the cost driver and the parameter set is small;
the objective needs no gradients.

Pre-period obstruction input
----------------------------
Camera violation records only exist once cameras run, so there is no
camera-based obstruction rate for the pre period. How to fill that gap is an
open decision (see docs/obstruction_measure.md). The
choice is an explicit ``ObstructionConfig`` argument:

- ``FIT_PRE`` (default, "Option C"): the pre-period obstruction rate is a
  free calibration parameter, one per time period. Pre-period scenario
  inputs for obstruction are ignored. Post-period obstruction comes from
  scenario_inputs.csv (camera data).
- ``OBSERVED``: the pre-period rate is read from scenario_inputs.csv, like
  every other input. Use this when a measured pre-period value exists.

The sensitivity sweep ("Option D") is in ``citylab.sensitivity``.

TODO (open decision): camera violation counts are not the same quantity as
obstruction events per hour seen by the simulator; cameras sample only when
an equipped bus passes. Per MTA's ACE page (as quoted in the project brief,
not retrieved here), a vehicle standing in a bus lane is ticketed only if it
stays more than 5 minutes and is seen by two buses, so shorter blockages
that still delay buses are not counted. Which violation types and statuses
count is also a choice (see docs/obstruction_measure.md). No conversion is
applied here. Under FIT_PRE the
pre value is fitted in simulator units while the post value is in camera
units, so any scale mismatch goes straight into the predicted change.
"""

from __future__ import annotations

import enum
import itertools
import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from statistics import fmean
from typing import Mapping, Sequence, Union

from citylab.adapters.base import SimulatorAdapter, SimulatorError, SimulatorUnavailableError
from citylab.data.loader import CorridorDataset, DataValidationError, Phase
from citylab.scenario import OBSTRUCTION_INPUT, Scenario

Key = tuple[str, str]  # (month, time_period)

PRE_RATE_PREFIX = "pre_obstruction_rate:"
"""Grid dimension name prefix for fitted pre-period obstruction, followed by the time period."""

DEFAULT_TIE_TOL_MPH = 0.01
"""Reporting threshold: candidates within this RMSE of the best are listed as near-best."""


class ObstructionOption(str, enum.Enum):
    FIT_PRE = "fit_pre"
    OBSERVED = "observed"


PreCandidates = Union[Sequence[float], Mapping[str, Sequence[float]]]


@dataclass(frozen=True)
class ObstructionConfig:
    """How the pre-period obstruction input is obtained.

    ``pre_candidates`` (FIT_PRE only) is either one list used for every time
    period, or a mapping from time period to its own list.
    """

    option: ObstructionOption = ObstructionOption.FIT_PRE
    pre_candidates: PreCandidates = ()
    input_name: str = OBSTRUCTION_INPUT

    def candidates_for(self, time_period: str) -> tuple[float, ...]:
        c = self.pre_candidates
        if isinstance(c, Mapping):
            if time_period not in c:
                raise ValueError(f"no pre-period obstruction candidates for time period {time_period!r}")
            c = c[time_period]
        values = tuple(float(v) for v in c)
        if not values:
            raise ValueError(
                "ObstructionOption.FIT_PRE needs pre_candidates "
                "(candidate pre-period obstruction rates to fit)"
            )
        if any(v < 0 or not math.isfinite(v) for v in values):
            raise ValueError(f"pre-period obstruction candidates must be finite and >= 0, got {values}")
        return values


@dataclass(frozen=True)
class CalibrationResult:
    params: dict[str, float]
    rmse_mph: float
    n_targets: int
    n_candidates: int
    n_failed_candidates: int
    simulated_mph: dict[Key, float] = field(default_factory=dict)
    observed_mph: dict[Key, float] = field(default_factory=dict)
    obstruction_option: str = ObstructionOption.FIT_PRE.value
    fitted_pre_obstruction: dict[str, float] = field(default_factory=dict)
    near_best: tuple[dict[str, float], ...] = ()
    """Every candidate (params plus fitted pre rates, and its ``rmse_mph``)
    within the tie tolerance of the best. More than one entry with different
    values means the pre-period data does not pin those values down."""


def build_scenarios(ds: CorridorDataset, phase: Phase, require_inputs: bool = True) -> dict[Key, Scenario]:
    """One scenario per observed (month, time_period) in ``phase``.

    With ``require_inputs=False`` a missing inputs row gives an empty input
    set instead of an error (used for the pre period under FIT_PRE).
    """
    out = {}
    for key in ds.corridor_speeds(phase):
        inputs = ds.inputs_for(*key) if require_inputs else dict(ds.inputs.get(key, {}))
        out[key] = Scenario(
            corridor_id=ds.corridor.corridor_id,
            label=f"{phase.value}:{key[0]}:{key[1]}",
            inputs=inputs,
        )
    return out


PERIOD_SEP = "@"
"""``name@period`` parameters apply only to scenarios of that time period."""


def params_for(params: Mapping[str, float], time_period: str) -> dict[str, float]:
    """Resolve per-period parameters (``name@period``) for one time period.

    A per-period value overrides a global value of the same name. Per-period
    values for other periods are dropped.
    """
    out = {k: v for k, v in params.items() if PERIOD_SEP not in k}
    for k, v in params.items():
        if PERIOD_SEP in k:
            name, period = k.split(PERIOD_SEP, 1)
            if period == time_period:
                out[name] = v
    return out


RunCache = dict
"""Maps a run key (scenario, inputs, params, seed) to mean bus speed."""


def _run_key(sc: Scenario, params: Mapping[str, float], seed: int) -> tuple:
    return (sc.corridor_id, sc.label, tuple(sorted(sc.inputs.items())), tuple(sorted(params.items())), seed)


def simulate(
    adapter: SimulatorAdapter,
    scenarios: Mapping[Key, Scenario],
    params: Mapping[str, float],
    seeds: Sequence[int] = (0,),
    cache: RunCache | None = None,
    workers: int = 1,
) -> dict[Key, float]:
    """Mean simulated bus speed per scenario, averaged over ``seeds``.

    ``cache`` (optional) reuses results of identical runs, which recur in a
    grid search when a parameter only affects some scenarios. ``workers``
    runs simulations in parallel threads; adapters must be safe to call
    concurrently (the SUMO adapter uses a separate run directory per call).
    """
    cache = {} if cache is None else cache
    jobs = {}
    eff = {key: params_for(params, key[1]) for key in scenarios}
    for key, sc in scenarios.items():
        for s in seeds:
            rk = _run_key(sc, eff[key], s)
            if rk not in cache:
                jobs[rk] = (Scenario(sc.corridor_id, sc.label, sc.inputs, seed=s), eff[key])

    def run(item):
        rk, (scn, p) = item
        return rk, adapter.run(scn, p).mean_bus_speed_mph

    if workers > 1 and len(jobs) > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(run, jobs.items()))
    else:
        results = [run(item) for item in jobs.items()]
    cache.update(results)
    return {key: fmean(cache[_run_key(sc, eff[key], s)] for s in seeds) for key, sc in scenarios.items()}


def rmse(predicted: Mapping[Key, float], observed: Mapping[Key, float]) -> float:
    if set(predicted) != set(observed):
        raise ValueError("predicted and observed keys differ")
    if not observed:
        raise ValueError("no values to compare")
    return math.sqrt(fmean((predicted[k] - observed[k]) ** 2 for k in observed))


def _require_input(scenarios: Mapping[Key, Scenario], name: str, phase: Phase) -> None:
    missing = sorted(k for k, sc in scenarios.items() if name not in sc.inputs)
    if missing:
        raise DataValidationError(f"{phase.value}-period scenario inputs lack {name!r} for {missing}")


def _with_pre_rates(
    base: Mapping[Key, Scenario], rates: Mapping[str, float], input_name: str
) -> dict[Key, Scenario]:
    return {
        key: Scenario(sc.corridor_id, sc.label, {**sc.inputs, input_name: rates[key[1]]}, sc.seed)
        for key, sc in base.items()
    }


def calibrate(
    adapter: SimulatorAdapter,
    ds: CorridorDataset,
    space: Mapping[str, Sequence[float]],
    seeds: Sequence[int] = (0,),
    obstruction: ObstructionConfig | None = None,
    tie_tol_mph: float = DEFAULT_TIE_TOL_MPH,
    workers: int = 1,
    progress: "callable | None" = None,
) -> CalibrationResult:
    """Pick the parameter combination with lowest RMSE on pre-enforcement data.

    Only PRE observations are used. Ties go to the first combination in grid
    order; see ``CalibrationResult.near_best`` for how many candidates tied.
    Combinations for which the simulator fails are skipped and counted; an
    unavailable simulator is raised immediately.
    """
    obstruction = obstruction or ObstructionConfig()
    if not space or any(len(v) == 0 for v in space.values()):
        raise ValueError("parameter space must name at least one parameter, each with candidates")
    if any(n.startswith(PRE_RATE_PREFIX) for n in space):
        raise ValueError(f"parameter names starting with {PRE_RATE_PREFIX!r} are reserved")
    if not adapter.is_available():
        raise SimulatorUnavailableError(f"simulator {adapter.name!r} is not available")

    observed = ds.corridor_speeds(Phase.PRE)
    fit_pre = obstruction.option is ObstructionOption.FIT_PRE
    base = build_scenarios(ds, Phase.PRE, require_inputs=not fit_pre)
    grid: dict[str, Sequence[float]] = dict(space)
    if fit_pre:
        for tp in sorted({tp for _, tp in observed}):
            grid[PRE_RATE_PREFIX + tp] = obstruction.candidates_for(tp)
    else:
        _require_input(base, obstruction.input_name, Phase.PRE)

    names = list(grid)
    scored: list[tuple[float, dict[str, float], dict[Key, float]]] = []
    n_candidates = n_failed = 0
    cache: RunCache = {}
    n_total = math.prod(len(grid[n]) for n in names)
    for combo in itertools.product(*(grid[n] for n in names)):
        n_candidates += 1
        full = dict(zip(names, map(float, combo)))
        params = {k: v for k, v in full.items() if not k.startswith(PRE_RATE_PREFIX)}
        rates = {k[len(PRE_RATE_PREFIX):]: v for k, v in full.items() if k.startswith(PRE_RATE_PREFIX)}
        scenarios = _with_pre_rates(base, rates, obstruction.input_name) if fit_pre else base
        try:
            sim = simulate(adapter, scenarios, params, seeds, cache=cache, workers=workers)
        except SimulatorUnavailableError:
            raise
        except SimulatorError:
            n_failed += 1
            continue
        scored.append((rmse(sim, observed), full, sim))
        if progress is not None:
            progress(n_candidates, n_total, len(cache))
    if not scored:
        raise SimulatorError(f"all {n_candidates} parameter combinations failed to simulate")

    best_score, best_full, best_sim = min(scored, key=lambda t: t[0])  # min keeps the first on ties
    near = tuple({**full, "rmse_mph": s} for s, full, _ in scored if s <= best_score + tie_tol_mph)
    return CalibrationResult(
        params={k: v for k, v in best_full.items() if not k.startswith(PRE_RATE_PREFIX)},
        rmse_mph=best_score,
        n_targets=len(observed),
        n_candidates=n_candidates,
        n_failed_candidates=n_failed,
        simulated_mph=best_sim,
        observed_mph=observed,
        obstruction_option=obstruction.option.value,
        fitted_pre_obstruction={
            k[len(PRE_RATE_PREFIX):]: v for k, v in best_full.items() if k.startswith(PRE_RATE_PREFIX)
        },
        near_best=near,
    )


def predict(
    adapter: SimulatorAdapter,
    ds: CorridorDataset,
    params: Mapping[str, float],
    phase: Phase = Phase.POST,
    seeds: Sequence[int] = (0,),
    obstruction_input: str | None = OBSTRUCTION_INPUT,
    workers: int = 1,
) -> dict[Key, float]:
    """Simulate ``phase`` with fixed (calibrated) parameters.

    Only the scenario inputs change between phases; post-period speed
    observations are never read here. If ``obstruction_input`` is set, every
    scenario must provide it (post-period obstruction comes from camera data
    under every option).
    """
    scenarios = build_scenarios(ds, phase)
    if obstruction_input:
        _require_input(scenarios, obstruction_input, phase)
    return simulate(adapter, scenarios, params, seeds, workers=workers)
