"""Sensitivity of the predicted change to the assumed pre-period obstruction ("Option D").

Instead of fitting the pre-period obstruction rate, fix it at multiples of a
reference rate, calibrate the remaining parameters for each, and report how
much the predicted post-enforcement change moves. If the prediction swings
widely across multiples, the rediscovery test result depends mostly on the
pre-period assumption.

TODO (open decision): the reference rate has no agreed source. It is a
required argument with no default so that no value is assumed silently.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Mapping, Sequence, Union

from citylab.adapters.base import SimulatorAdapter
from citylab.calibration import ObstructionConfig, ObstructionOption
from citylab.data.loader import CorridorDataset, Phase
from citylab.evaluation import ALL_PERIODS, run_evaluation
from citylab.scenario import OBSTRUCTION_INPUT

DEFAULT_MULTIPLIERS = (0.5, 1.0, 2.0)

ReferenceRate = Union[float, Mapping[str, float]]


@dataclass(frozen=True)
class SensitivityRow:
    multiplier: float
    time_period: str
    pre_obstruction_rate: float | None
    """Assumed pre rate for this time period; None on the ``all`` row."""
    params: dict[str, float]
    pre_rmse_mph: float
    n_near_best: int
    observed_change_mph: float
    predicted_change_mph: float
    error_mph: float
    observed_change_pct: float
    predicted_change_pct: float
    error_pct_points: float


def _reference_by_period(reference_rate: ReferenceRate, periods: Sequence[str]) -> dict[str, float]:
    if isinstance(reference_rate, Mapping):
        missing = [tp for tp in periods if tp not in reference_rate]
        if missing:
            raise ValueError(f"reference_rate has no value for time period(s) {missing}")
        ref = {tp: float(reference_rate[tp]) for tp in periods}
    else:
        ref = {tp: float(reference_rate) for tp in periods}
    for tp, v in ref.items():
        if not (math.isfinite(v) and v > 0):
            raise ValueError(f"reference_rate for {tp!r} must be finite and > 0, got {v}")
    return ref


def obstruction_sensitivity(
    adapter: SimulatorAdapter,
    ds: CorridorDataset,
    space: Mapping[str, Sequence[float]],
    reference_rate: ReferenceRate,
    multipliers: Sequence[float] = DEFAULT_MULTIPLIERS,
    seeds: Sequence[int] = (0,),
    input_name: str = OBSTRUCTION_INPUT,
    workers: int = 1,
    progress=None,
) -> list[SensitivityRow]:
    """Sweep the pre-period obstruction rate over ``reference_rate * multipliers``.

    ``reference_rate`` is events per hour, either one value for all time
    periods or a mapping per time period. TODO: source not decided.

    For each multiplier the other parameters in ``space`` are calibrated on
    pre-period speeds with the pre rate held fixed, then post speeds are
    predicted from post-period (camera) inputs. Returns one row per
    multiplier and time period, plus an ``all`` row per multiplier.
    """
    if not multipliers:
        raise ValueError("multipliers is empty")
    if any(not (math.isfinite(m) and m >= 0) for m in multipliers):
        raise ValueError(f"multipliers must be finite and >= 0, got {tuple(multipliers)}")
    periods = sorted({tp for _, tp in ds.corridor_speeds(Phase.PRE)})
    ref = _reference_by_period(reference_rate, periods)

    rows: list[SensitivityRow] = []
    for m in multipliers:
        pre = {tp: ref[tp] * m for tp in periods}
        cfg = ObstructionConfig(
            option=ObstructionOption.FIT_PRE,
            pre_candidates={tp: (rate,) for tp, rate in pre.items()},
            input_name=input_name,
        )
        report = run_evaluation(adapter, ds, space, seeds, cfg, workers=workers, progress=progress)
        cal = report.calibration
        for c in report.comparisons:
            rows.append(
                SensitivityRow(
                    multiplier=float(m),
                    time_period=c.time_period,
                    pre_obstruction_rate=None if c.time_period == ALL_PERIODS else pre[c.time_period],
                    params=dict(cal.params),
                    pre_rmse_mph=cal.rmse_mph,
                    n_near_best=len(cal.near_best),
                    observed_change_mph=c.observed_change_mph,
                    predicted_change_mph=c.predicted_change_mph,
                    error_mph=c.error_mph,
                    observed_change_pct=c.observed_change_pct,
                    predicted_change_pct=c.predicted_change_pct,
                    error_pct_points=c.error_pct_points,
                )
            )
    return rows


def rows_as_dicts(rows: Sequence[SensitivityRow]) -> list[dict]:
    return [asdict(r) for r in rows]


def format_table(rows: Sequence[SensitivityRow]) -> str:
    header = (
        f"{'mult':>5} {'period':<10} {'pre rate/h':>10} {'pre RMSE':>9} "
        f"{'obs chg':>8} {'pred chg':>9} {'err mph':>8} {'err pp':>7}"
    )
    lines = [header]
    for r in rows:
        rate = "" if r.pre_obstruction_rate is None else f"{r.pre_obstruction_rate:.3g}"
        lines.append(
            f"{r.multiplier:>5.2g} {r.time_period:<10} {rate:>10} {r.pre_rmse_mph:>9.3f} "
            f"{r.observed_change_mph:>8.3f} {r.predicted_change_mph:>9.3f} {r.error_mph:>8.3f} {r.error_pct_points:>7.2f}"
        )
    return "\n".join(lines)
