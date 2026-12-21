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
