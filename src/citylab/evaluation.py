"""Compare predicted and observed change in bus speed after enforcement.

For each time period (and all periods together):

    observed_change  = mean(observed post)  - mean(observed pre)
    predicted_change = mean(predicted post) - mean(simulated pre)
    error            = predicted_change - observed_change

The predicted change is taken relative to the model's own pre-period
speeds, not the observed ones, so a constant calibration bias does not show
up as prediction error. Percent changes use the matching pre-period mean as
the base. Means are unweighted over months.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from statistics import fmean
from typing import Mapping, Sequence

from citylab.adapters.base import SimulatorAdapter
from citylab.calibration import CalibrationResult, Key, ObstructionConfig, calibrate, predict
from citylab.data.loader import CorridorDataset, Phase

ALL_PERIODS = "all"


@dataclass(frozen=True)
class ChangeComparison:
    time_period: str
    n_pre_months: int
    n_post_months: int
    observed_pre_mph: float
    observed_post_mph: float
    simulated_pre_mph: float
    predicted_post_mph: float
    observed_change_mph: float
    predicted_change_mph: float
    error_mph: float
    abs_error_mph: float
    observed_change_pct: float
    predicted_change_pct: float
    error_pct_points: float


def change_comparison(
    time_period: str,
    observed_pre: Sequence[float],
    observed_post: Sequence[float],
    simulated_pre: Sequence[float],
    predicted_post: Sequence[float],
) -> ChangeComparison:
    if len(observed_pre) != len(simulated_pre) or len(observed_post) != len(predicted_post):
        raise ValueError("observed and simulated series must have matching lengths")
    if not observed_pre or not observed_post:
        raise ValueError("need at least one pre and one post value")
    o_pre, o_post = fmean(observed_pre), fmean(observed_post)
    s_pre, p_post = fmean(simulated_pre), fmean(predicted_post)
    if o_pre <= 0 or s_pre <= 0:
        raise ValueError("pre-period mean speed must be positive")
    o_chg, p_chg = o_post - o_pre, p_post - s_pre
    o_pct, p_pct = 100.0 * o_chg / o_pre, 100.0 * p_chg / s_pre
    return ChangeComparison(
        time_period=time_period,
        n_pre_months=len(observed_pre),
        n_post_months=len(observed_post),
        observed_pre_mph=o_pre,
        observed_post_mph=o_post,
        simulated_pre_mph=s_pre,
        predicted_post_mph=p_post,
        observed_change_mph=o_chg,
        predicted_change_mph=p_chg,
        error_mph=p_chg - o_chg,
        abs_error_mph=abs(p_chg - o_chg),
        observed_change_pct=o_pct,
        predicted_change_pct=p_pct,
        error_pct_points=p_pct - o_pct,
    )


def compare_by_period(
    observed_pre: Mapping[Key, float],
    observed_post: Mapping[Key, float],
    simulated_pre: Mapping[Key, float],
    predicted_post: Mapping[Key, float],
) -> list[ChangeComparison]:
    """One comparison per time period present in both phases, plus ``all``.

    ``all`` uses only time periods present in both phases, so a period
    observed in only one phase cannot shift the result.
    """
    if set(observed_pre) != set(simulated_pre) or set(observed_post) != set(predicted_post):
        raise ValueError("simulated keys must match observed keys")
    periods = sorted({tp for _, tp in observed_pre} & {tp for _, tp in observed_post})
    if not periods:
        raise ValueError("no time period has both pre and post observations")

    def pick(pre_tps: set[str]):
        pre_keys = sorted(k for k in observed_pre if k[1] in pre_tps)
        post_keys = sorted(k for k in observed_post if k[1] in pre_tps)
        return (
            [observed_pre[k] for k in pre_keys],
            [observed_post[k] for k in post_keys],
            [simulated_pre[k] for k in pre_keys],
            [predicted_post[k] for k in post_keys],
        )

    out = [change_comparison(tp, *pick({tp})) for tp in periods]
    out.append(change_comparison(ALL_PERIODS, *pick(set(periods))))
    return out


@dataclass(frozen=True)
class EvaluationReport:
    corridor_id: str
    corridor_name: str
    adapter: str
    data_sources: list[str]
    calibration: CalibrationResult
    predicted_post_mph: dict[Key, float]
    observed_post_mph: dict[Key, float]
    comparisons: list[ChangeComparison]

    def to_dict(self) -> dict:
        def keyed(d: Mapping[Key, float]) -> list[dict]:
            return [{"month": m, "time_period": tp, "speed_mph": v} for (m, tp), v in sorted(d.items())]

        cal = self.calibration
        return {
            "corridor_id": self.corridor_id,
            "corridor_name": self.corridor_name,
            "adapter": self.adapter,
            "data_sources": self.data_sources,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "calibration": {
                "params": cal.params,
                "rmse_mph": cal.rmse_mph,
                "n_targets": cal.n_targets,
                "n_candidates": cal.n_candidates,
                "n_failed_candidates": cal.n_failed_candidates,
                "obstruction_option": cal.obstruction_option,
                "fitted_pre_obstruction": cal.fitted_pre_obstruction,
                "near_best": list(cal.near_best),
                "observed_pre": keyed(cal.observed_mph),
                "simulated_pre": keyed(cal.simulated_mph),
            },
            "observed_post": keyed(self.observed_post_mph),
            "predicted_post": keyed(self.predicted_post_mph),
            "comparisons": [asdict(c) for c in self.comparisons],
        }


def run_evaluation(
    adapter: SimulatorAdapter,
    ds: CorridorDataset,
    space: Mapping[str, Sequence[float]],
    seeds: Sequence[int] = (0,),
    obstruction: ObstructionConfig | None = None,
    workers: int = 1,
    progress=None,
) -> EvaluationReport:
    obstruction = obstruction or ObstructionConfig()
    cal = calibrate(adapter, ds, space, seeds, obstruction, workers=workers, progress=progress)
    predicted = predict(adapter, ds, cal.params, Phase.POST, seeds, obstruction.input_name, workers=workers)
    observed_post = ds.corridor_speeds(Phase.POST)
    sources = sorted({ds.corridor.source} | {o.source for o in ds.speeds})
    return EvaluationReport(
        corridor_id=ds.corridor.corridor_id,
        corridor_name=ds.corridor.corridor_name,
        adapter=adapter.name,
        data_sources=sources,
        calibration=cal,
        predicted_post_mph=predicted,
        observed_post_mph=observed_post,
        comparisons=compare_by_period(cal.observed_mph, observed_post, cal.simulated_mph, predicted),
    )


def write_report(report: EvaluationReport, path: Path | str) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8")
    return path


def format_summary(report: EvaluationReport) -> str:
    lines = [
        f"Corridor: {report.corridor_id} ({report.corridor_name})",
        f"Adapter: {report.adapter}",
        f"Data sources: {', '.join(report.data_sources)}",
        f"Calibrated params: {report.calibration.params}  (pre RMSE {report.calibration.rmse_mph:.3f} mph)",
        f"Pre-period obstruction: option {report.calibration.obstruction_option}"
        + (f", fitted {report.calibration.fitted_pre_obstruction}" if report.calibration.fitted_pre_obstruction else ""),
    ]
    n_near = len(report.calibration.near_best)
    if n_near > 1:
        lines.append(
            f"WARNING: {n_near} candidates are within the tie tolerance of the best fit; "
            "the pre-period data does not pin down a unique parameter set (see near_best in the results file)."
        )
    lines += [
        "",
        f"{'period':<10} {'obs chg mph':>12} {'pred chg mph':>13} {'error mph':>10} {'obs %':>7} {'pred %':>7} {'err pp':>7}",
    ]
    for c in report.comparisons:
        lines.append(
            f"{c.time_period:<10} {c.observed_change_mph:>12.3f} {c.predicted_change_mph:>13.3f} "
            f"{c.error_mph:>10.3f} {c.observed_change_pct:>7.2f} {c.predicted_change_pct:>7.2f} {c.error_pct_points:>7.2f}"
        )
    return "\n".join(lines)
