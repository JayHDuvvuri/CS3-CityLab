"""Pre-period obstruction options, run on the synthetic fixture.

The fixture's pre-period violation rates were generated per month
(peak 30/34/26, off-peak 12/15/10 per hour) with blockage_delay_s = 40.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from citylab.ace_rediscovery import main
from citylab.calibration import (
    ObstructionConfig,
    ObstructionOption,
    calibrate,
    predict,
)
from citylab.data import DataValidationError, Phase, load_corridor_dataset
from citylab.evaluation import run_evaluation
from citylab.scenario import OBSTRUCTION_INPUT

from fakes import FakeAdapter

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_corridor"
FIXED_DELAY = {"free_speed_mph": [10.0], "blockage_delay_s": [40.0]}
PRE_CANDIDATES = (10.0, 12.0, 20.0, 30.0, 40.0)


@pytest.fixture
def ds():
    return load_corridor_dataset(FIXTURE, "SYN-1")


@pytest.fixture
def ds_no_pre_inputs(tmp_path):
    """Fixture with every pre-period scenario input removed, as with real ACE data."""
    d = tmp_path / "data"
    shutil.copytree(FIXTURE, d)
    path = d / "scenario_inputs.csv"
    keep = [l for l in path.read_text().splitlines() if not any(m in l for m in ("2023-01", "2023-02", "2023-03"))]
    path.write_text("\n".join(keep) + "\n")
    return load_corridor_dataset(d, "SYN-1")


def _pre_calls(adapter):
    return [(sc, p) for sc, p in adapter.calls if sc.label.startswith("pre:")]


def test_default_option_is_fit_pre():
    assert ObstructionConfig().option is ObstructionOption.FIT_PRE


def test_fit_pre_requires_candidates(ds):
    with pytest.raises(ValueError, match="pre_candidates"):
        calibrate(FakeAdapter(), ds, FIXED_DELAY)


@pytest.mark.parametrize("bad", [(-1.0,), (float("nan"),)])
def test_fit_pre_rejects_invalid_candidates(ds, bad):
    with pytest.raises(ValueError, match="finite"):
        calibrate(FakeAdapter(), ds, FIXED_DELAY, obstruction=ObstructionConfig(pre_candidates=bad))


def test_reserved_parameter_prefix(ds):
    with pytest.raises(ValueError, match="reserved"):
        calibrate(FakeAdapter(), ds, {"pre_obstruction_rate:peak": [1.0]}, obstruction=ObstructionConfig(pre_candidates=(1.0,)))


def test_fit_pre_fits_one_rate_per_time_period(ds):
    adapter = FakeAdapter()
    result = calibrate(adapter, ds, FIXED_DELAY, obstruction=ObstructionConfig(pre_candidates=PRE_CANDIDATES))
    assert result.obstruction_option == "fit_pre"
    # closest candidates to the generating means (peak 30, off-peak 12.3)
    assert result.fitted_pre_obstruction == {"off_peak": 12.0, "peak": 30.0}
    assert "pre_obstruction_rate:peak" not in result.params
    assert result.n_candidates == len(PRE_CANDIDATES) ** 2
    # pre scenarios use the candidate value, not the per-month value in the data
    for sc, _ in _pre_calls(adapter):
        assert sc.inputs[OBSTRUCTION_INPUT] in PRE_CANDIDATES
    best_peak = [sc for sc, p in _pre_calls(adapter) if sc.label.endswith(":peak")]
    assert any(sc.inputs[OBSTRUCTION_INPUT] == 30.0 for sc in best_peak)
    # per-month variation is not captured by a constant rate, so the fit is not exact
    assert 0 < result.rmse_mph < 0.2


def test_fit_pre_works_without_pre_inputs(ds_no_pre_inputs):
    result = calibrate(
        FakeAdapter(), ds_no_pre_inputs, FIXED_DELAY, obstruction=ObstructionConfig(pre_candidates=PRE_CANDIDATES)
    )
    assert result.fitted_pre_obstruction == {"off_peak": 12.0, "peak": 30.0}


def test_observed_option_needs_pre_inputs(ds_no_pre_inputs):
    with pytest.raises(DataValidationError, match="no scenario inputs"):
        calibrate(
            FakeAdapter(), ds_no_pre_inputs, FIXED_DELAY,
            obstruction=ObstructionConfig(option=ObstructionOption.OBSERVED),
        )


def test_per_time_period_candidates(ds):
    cfg = ObstructionConfig(pre_candidates={"peak": (25.0, 30.0), "off_peak": (12.0,)})
    result = calibrate(FakeAdapter(), ds, FIXED_DELAY, obstruction=cfg)
    assert result.n_candidates == 2
    assert result.fitted_pre_obstruction == {"off_peak": 12.0, "peak": 30.0}
    with pytest.raises(ValueError, match="off_peak"):
        calibrate(FakeAdapter(), ds, FIXED_DELAY, obstruction=ObstructionConfig(pre_candidates={"peak": (1.0,)}))


def test_post_prediction_uses_camera_inputs(ds):
    adapter = FakeAdapter()
    predict(adapter, ds, {"free_speed_mph": 10.0, "blockage_delay_s": 40.0})
    for sc, _ in adapter.calls:
        assert sc.label.startswith("post:")
        month, tp = sc.label.split(":")[1:]
        assert sc.inputs[OBSTRUCTION_INPUT] == ds.inputs[(month, tp)][OBSTRUCTION_INPUT]


def test_post_prediction_requires_obstruction_input(tmp_path):
    d = tmp_path / "data"
    shutil.copytree(FIXTURE, d)
    path = d / "scenario_inputs.csv"
    path.write_text(path.read_text().replace("2023-07,peak,bus_lane_violations_per_hour", "2023-07,peak,other_input"))
    ds = load_corridor_dataset(d, "SYN-1")
    with pytest.raises(DataValidationError, match="post-period scenario inputs lack"):
        predict(FakeAdapter(), ds, {"free_speed_mph": 10.0, "blockage_delay_s": 40.0})


def test_fit_pre_cannot_separate_rate_from_duration(ds):
    """Speed data alone cannot tell 30/h x 40 s from 60/h x 20 s.

    In the fake model only rate x delay matters, so both fit the pre period
    equally well but predict different post speeds. ``near_best`` exposes
    this instead of silently picking one.
    """
    space = {"free_speed_mph": [10.0], "blockage_delay_s": [20.0, 40.0]}
    cfg = ObstructionConfig(pre_candidates={"peak": (30.0, 60.0), "off_peak": (12.0, 24.0)})
    result = calibrate(FakeAdapter(), ds, space, obstruction=cfg, tie_tol_mph=1e-9)
    delays = {c["blockage_delay_s"] for c in result.near_best}
    assert delays == {20.0, 40.0}
    preds = {
        d: predict(FakeAdapter(), ds, {"free_speed_mph": 10.0, "blockage_delay_s": d})[("2023-07", "peak")]
        for d in delays
    }
    assert preds[20.0] != pytest.approx(preds[40.0])


def test_run_evaluation_reports_option(ds, tmp_path):
    report = run_evaluation(FakeAdapter(), ds, FIXED_DELAY, obstruction=ObstructionConfig(pre_candidates=PRE_CANDIDATES))
    d = report.to_dict()["calibration"]
    assert d["obstruction_option"] == "fit_pre"
    assert d["fitted_pre_obstruction"] == {"off_peak": 12.0, "peak": 30.0}
    assert d["near_best"]


def test_cli_fit_pre(tmp_path, capsys):
    out = tmp_path / "r.json"
    argv = ["--data-dir", str(FIXTURE), "--corridor", "SYN-1",
            "--param", "free_speed_mph=10", "--param", "blockage_delay_s=40", "--out", str(out)]
    fake = lambda corridor, args: FakeAdapter()  # noqa: E731
    assert main(argv, adapter_factory=fake) == 2
    assert "needs --pre-obstruction" in capsys.readouterr().err
    assert main(argv + ["--pre-obstruction", "12,30"], adapter_factory=fake) == 0
    data = json.loads(out.read_text())
    assert data["calibration"]["fitted_pre_obstruction"] == {"off_peak": 12.0, "peak": 30.0}


# --- Option D: sensitivity sweep ---

from citylab.sensitivity import (  # noqa: E402
    DEFAULT_MULTIPLIERS,
    format_table,
    obstruction_sensitivity,
    rows_as_dicts,
)

# Fixture generating means: peak 30/h, off-peak about 12.3/h.
REFERENCE = {"peak": 30.0, "off_peak": 12.0}


def test_sensitivity_default_multipliers(ds):
    assert DEFAULT_MULTIPLIERS == (0.5, 1.0, 2.0)
    rows = obstruction_sensitivity(FakeAdapter(), ds, FIXED_DELAY, REFERENCE)
    assert [(r.multiplier, r.time_period) for r in rows] == [
        (m, tp) for m in (0.5, 1.0, 2.0) for tp in ("off_peak", "peak", "all")
    ]
    peak = {r.multiplier: r for r in rows if r.time_period == "peak"}
    assert peak[0.5].pre_obstruction_rate == 15.0
    assert peak[2.0].pre_obstruction_rate == 60.0
    assert all(r.pre_obstruction_rate is None for r in rows if r.time_period == "all")


def test_sensitivity_prediction_moves_with_assumed_pre_rate(ds):
    rows = [r for r in obstruction_sensitivity(FakeAdapter(), ds, FIXED_DELAY, REFERENCE) if r.time_period == "all"]
    by_m = {r.multiplier: r for r in rows}
    # a higher assumed pre rate means slower simulated pre speeds, so a larger predicted gain
    assert by_m[0.5].predicted_change_mph < by_m[1.0].predicted_change_mph < by_m[2.0].predicted_change_mph
    # the observed change does not depend on the assumption
    assert len({round(r.observed_change_mph, 12) for r in rows}) == 1
    # the reference closest to the generating rates gives the smallest error
    assert min(rows, key=lambda r: abs(r.error_mph)).multiplier == 1.0


def test_sensitivity_scalar_reference_applies_to_all_periods(ds):
    rows = obstruction_sensitivity(FakeAdapter(), ds, FIXED_DELAY, 20.0, multipliers=(1.0,))
    assert {r.pre_obstruction_rate for r in rows if r.time_period != "all"} == {20.0}


def test_sensitivity_works_without_pre_inputs(ds_no_pre_inputs):
    rows = obstruction_sensitivity(FakeAdapter(), ds_no_pre_inputs, FIXED_DELAY, REFERENCE)
    assert len(rows) == 9


def test_sensitivity_recalibrates_other_params(ds):
    space = {"free_speed_mph": [9.0, 10.0, 11.0], "blockage_delay_s": [40.0]}
    rows = obstruction_sensitivity(FakeAdapter(), ds, space, REFERENCE, multipliers=(0.5, 2.0))
    speeds = {r.multiplier: r.params["free_speed_mph"] for r in rows if r.time_period == "all"}
    # lower assumed obstruction is compensated by a lower free speed, and vice versa
    assert speeds[0.5] < speeds[2.0]


@pytest.mark.parametrize(
    "reference,multipliers,match",
    [
        (0.0, (1.0,), "> 0"),
        (float("nan"), (1.0,), "> 0"),
        ({"peak": 30.0}, (1.0,), "off_peak"),
        (30.0, (), "empty"),
        (30.0, (-1.0,), ">= 0"),
    ],
)
def test_sensitivity_validation(ds, reference, multipliers, match):
    with pytest.raises(ValueError, match=match):
        obstruction_sensitivity(FakeAdapter(), ds, FIXED_DELAY, reference, multipliers)


def test_sensitivity_reference_rate_is_required(ds):
    with pytest.raises(TypeError):
        obstruction_sensitivity(FakeAdapter(), ds, FIXED_DELAY)  # type: ignore[call-arg]


def test_sensitivity_table_output(ds):
    rows = obstruction_sensitivity(FakeAdapter(), ds, FIXED_DELAY, REFERENCE)
    table = format_table(rows)
    assert table.splitlines()[0].split()[:2] == ["mult", "period"]
    assert len(table.splitlines()) == 1 + len(rows)
    dicts = rows_as_dicts(rows)
    assert dicts[0]["multiplier"] == 0.5 and "error_mph" in dicts[0]


def test_cli_sweep(tmp_path, capsys):
    ref = tmp_path / "ref.csv"
    ref.write_text("time_period,violations_per_hour\npeak,30\noff_peak,12\n")
    out = tmp_path / "r.json"
    argv = ["--data-dir", str(FIXTURE), "--corridor", "SYN-1", "--param", "free_speed_mph=10",
            "--param", "blockage_delay_s=40", "--pre-obstruction", "12,30", "--out", str(out),
            "--sweep-reference-file", str(ref), "--sweep-reference-label", "test reference, provisional",
            "--workers", "2"]
    assert main(argv, adapter_factory=lambda c, a: FakeAdapter()) == 0
    data = json.loads(out.read_text())
    sweep = data["sensitivity_sweep"]
    assert sweep["reference_label"] == "test reference, provisional"
    assert sweep["reference_rate"] == {"peak": 30.0, "off_peak": 12.0}
    assert len(sweep["rows"]) == 9
    assert "wall_time_s" in data and data["workers"] == 2
    assert "Option D sensitivity sweep" in capsys.readouterr().out
