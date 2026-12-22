"""Stress-test logic with the fake adapter (no SUMO)."""

from __future__ import annotations

import pytest

from citylab.scenario import Scenario, SimulationResult
from citylab.stress import (
    CurbChange,
    CurbSite,
    ReliabilityCriterion,
    breaks,
    compare_fix,
    find_thresholds,
    reliability_metrics,
    stress_sweep,
)

from fakes import FakeAdapter

PARAMS = {"free_speed_mph": 10.0, "blockage_delay_s": 40.0, "background_scale": 1.0}
SCENARIO = Scenario("SYN-1", "base", {"bus_lane_violations_per_hour": 2.0})
CHANGE = CurbChange("synthetic loading zone", "test", (CurbSite("e1_0", 100.0),), duration_s=600.0)


def test_curb_change_from_dict():
    c = CurbChange.from_dict({"name": "x", "sites": [{"location": "e1_0", "pos": 5, "weight": 2}], "duration_s": 300})
    assert c.sites == (CurbSite("e1_0", 5.0, 2.0),) and c.duration_s == 300.0


def test_reliability_metrics_pool_trips():
    r1 = SimulationResult(5.0, 2, {"trip_durations_s": (720.0, 720.0), "trip_lengths_m": (1609.344, 1609.344)})
    r2 = SimulationResult(4.0, 1, {"trip_durations_s": (1440.0,), "trip_lengths_m": (1609.344,)})
    m = reliability_metrics([r1, r2])
    assert m["n_trips"] == 3
    assert m["mean_speed_mph"] == pytest.approx(3 / (2880 / 3600))
    assert m["p90_time_per_mile_s"] == pytest.approx(720 + 0.8 * 720)
    with pytest.raises(ValueError):
        reliability_metrics([SimulationResult(5.0, 1)])


def test_sweep_includes_baseline_and_degrades():
    rows = stress_sweep(FakeAdapter(), SCENARIO, PARAMS, CHANGE, levels=(5, 10, 20), seeds=(0, 1))
    assert [r.level for r in rows] == [0.0, 5.0, 10.0, 20.0]
    speeds = [r.mean_speed_mph for r in rows]
    assert speeds == sorted(speeds, reverse=True)
    assert rows[0].n_trips == 20


def test_threshold_interpolated_and_depends_on_traffic():
    rows = stress_sweep(FakeAdapter(), SCENARIO, PARAMS, CHANGE, levels=(5, 10, 15, 20, 30), traffic_factors=(0.5, 1.0, 1.5),
                        seeds=(0,))
    th = {t.traffic_factor: t for t in find_thresholds(rows, ReliabilityCriterion(10.0, 1000.0))}
    # speed / (1 + 0.01 L tf^2) drops 10% at L = 11.1 / tf^2
    assert th[1.0].level == pytest.approx(11.1, abs=1.0)
    assert th[1.5].level < th[1.0].level
    assert th[0.5].level is None  # 11.1 / 0.25 = 44/h, beyond the 30/h tested
    assert th[1.0].first_failing_level == 15.0
    assert th[1.0].reasons and "mean bus speed" in th[1.0].reasons[0]


def test_no_break_within_levels():
    rows = stress_sweep(FakeAdapter(), SCENARIO, PARAMS, CHANGE, levels=(1, 2), seeds=(0,))
    (t,) = find_thresholds(rows)
    assert t.level is None and t.first_failing_level is None


def test_breaks_reports_both_limits():
    rows = stress_sweep(FakeAdapter(), SCENARIO, PARAMS, CHANGE, levels=(60,), seeds=(0,))
    why = breaks(rows[1], rows[0], ReliabilityCriterion())
    assert len(why) == 2


def test_compare_fix():
    fix = CurbChange("relocated", "test", (CurbSite("c1_0", 10.0),))
    a = stress_sweep(FakeAdapter(), SCENARIO, PARAMS, CHANGE, levels=(10, 20, 30), seeds=(0,))
    # the fake treats any change the same; scale the fix's effect down by lower traffic to emulate improvement
    b = stress_sweep(FakeAdapter(), SCENARIO, {**PARAMS, "background_scale": 0.5}, fix, levels=(10, 20, 30), seeds=(0,))
    b = [type(r)(1.0, *list(r.__dict__.values())[1:]) for r in b]  # same traffic factor label for comparison
    cmp = compare_fix(a, b, CHANGE, fix)
    row = cmp.thresholds[0]
    assert row["threshold_without_fix"] is not None
    assert row["threshold_with_fix"] is None or row["threshold_with_fix"] > row["threshold_without_fix"]


def test_adapter_without_support_raises():
    from citylab.adapters.base import SimulatorAdapter

    class Plain(SimulatorAdapter):
        name = "plain"

        def is_available(self):
            return True

        def run(self, scenario, params):
            return SimulationResult(5.0, 1)

    with pytest.raises(NotImplementedError):
        Plain().apply_curb_change(CHANGE)


def test_speed_standard_error_across_seeds():
    rows = stress_sweep(FakeAdapter(), SCENARIO, PARAMS, CHANGE, levels=(10,), seeds=(0, 1, 2))
    assert rows[0].speed_se_mph == pytest.approx(0.0)  # the fake is deterministic
    single = stress_sweep(FakeAdapter(), SCENARIO, PARAMS, CHANGE, levels=(10,), seeds=(0,))
    assert single[0].speed_se_mph is None


def _seed_rows(durations_by_level):
    from citylab.stress import StressRow, reliability_metrics

    rows = []
    for level, seeds in durations_by_level.items():
        res = tuple(SimulationResult(5.0, len(d), {"trip_durations_s": d, "trip_lengths_m": [1609.344] * len(d)}) for d in seeds)
        m = reliability_metrics(res)
        rows.append(StressRow(1.0, level, m["n_trips"], m["mean_speed_mph"], m["p90_time_per_mile_s"], m["buffer_index"],
                              seed_results=res))
    return rows


def test_bootstrap_has_no_width_when_seeds_agree():
    from citylab.stress import bootstrap_ranges

    out = bootstrap_ranges(_seed_rows({0.0: [[600] * 5] * 3, 10.0: [[630] * 5] * 3, 20.0: [[900] * 5] * 3}))
    assert out["p90"][20.0] == pytest.approx((50, 50))
    assert out["p90"][0.0] == (0, 0)
    assert out["share_breaking"] == 1 and out["threshold"][0] == pytest.approx(out["threshold"][1])


def test_bootstrap_reports_when_only_some_seeds_break():
    from citylab.stress import bootstrap_ranges

    out = bootstrap_ranges(_seed_rows({0.0: [[600] * 5] * 3, 20.0: [[600] * 5, [600] * 5, [900] * 5]}))
    lo, hi = out["p90"][20.0]
    assert lo == 0 and hi == pytest.approx(50)
    assert 0 < out["share_breaking"] < 1
    assert out["threshold"][0] is not None and out["threshold"][1] is None


def test_bootstrap_needs_two_seeds():
    from citylab.stress import bootstrap_ranges

    with pytest.raises(ValueError, match="two runs"):
        bootstrap_ranges(_seed_rows({0.0: [[600]], 10.0: [[700]]}))
