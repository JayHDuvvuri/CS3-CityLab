from __future__ import annotations

from pathlib import Path

import pytest

from citylab.adapters.base import SimulatorError
from citylab.calibration import ObstructionConfig, ObstructionOption, calibrate, predict, rmse
from citylab.data import Phase, load_corridor_dataset

from fakes import FakeAdapter

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_corridor"
SPACE = {"free_speed_mph": [8.0, 9.0, 10.0, 11.0], "blockage_delay_s": [20.0, 30.0, 40.0, 50.0]}
OBSERVED = ObstructionConfig(option=ObstructionOption.OBSERVED)


@pytest.fixture
def ds():
    return load_corridor_dataset(FIXTURE, "SYN-1")


def test_recovers_generating_parameters(ds):
    # fixture was generated with free_speed=10, delay=40
    result = calibrate(FakeAdapter(), ds, SPACE, obstruction=OBSERVED)
    assert result.params == {"free_speed_mph": 10.0, "blockage_delay_s": 40.0}
    assert result.rmse_mph < 1e-3
    assert result.n_targets == 6
    assert result.n_candidates == 16
    assert result.n_failed_candidates == 0


def test_calibration_uses_only_pre_inputs(ds):
    adapter = FakeAdapter()
    calibrate(adapter, ds, SPACE, obstruction=OBSERVED)
    assert adapter.calls
    assert all(sc.label.startswith("pre:") for sc, _ in adapter.calls)


def test_predict_matches_fixture_post(ds):
    pred = predict(FakeAdapter(), ds, {"free_speed_mph": 10.0, "blockage_delay_s": 40.0})
    obs = ds.corridor_speeds(Phase.POST)
    assert set(pred) == set(obs)
    assert rmse(pred, obs) < 1e-3


def test_seeds_are_averaged(ds):
    adapter = FakeAdapter()
    predict(adapter, ds, {"free_speed_mph": 10.0, "blockage_delay_s": 40.0}, seeds=(1, 2, 3))
    assert sorted({sc.seed for sc, _ in adapter.calls}) == [1, 2, 3]


def test_failed_candidates_are_skipped(ds):
    class Flaky(FakeAdapter):
        def run(self, scenario, params):
            if params["free_speed_mph"] > 10:
                raise SimulatorError("boom")
            return super().run(scenario, params)

    result = calibrate(Flaky(), ds, SPACE, obstruction=OBSERVED)
    assert result.n_failed_candidates == 4
    assert result.params["free_speed_mph"] == 10.0


def test_all_failed_raises(ds):
    class Broken(FakeAdapter):
        def run(self, scenario, params):
            raise SimulatorError("boom")

    with pytest.raises(SimulatorError, match="all 16"):
        calibrate(Broken(), ds, SPACE, obstruction=OBSERVED)


@pytest.mark.parametrize("space", [{}, {"free_speed_mph": []}])
def test_empty_space_rejected(ds, space):
    with pytest.raises(ValueError):
        calibrate(FakeAdapter(), ds, space)


def test_rmse():
    assert rmse({"a": 1.0, "b": 3.0}, {"a": 2.0, "b": 2.0}) == pytest.approx(1.0)
    with pytest.raises(ValueError):
        rmse({"a": 1.0}, {"b": 1.0})


def test_unavailable_adapter_raises_immediately(ds):
    from citylab.adapters.base import SimulatorUnavailableError

    adapter = FakeAdapter(available=False)
    with pytest.raises(SimulatorUnavailableError):
        calibrate(adapter, ds, SPACE, obstruction=OBSERVED)
    assert adapter.calls == []


def test_cache_avoids_repeat_runs_and_keeps_result(ds):
    space = {"free_speed_mph": [9.0, 10.0], "blockage_delay_s": [40.0]}
    cfg = ObstructionConfig(pre_candidates=(12.0, 30.0))
    adapter = FakeAdapter()
    result = calibrate(adapter, ds, space, obstruction=cfg)
    # 2 free speeds x (peak rate only affects 3 peak scenarios, off-peak rate 3 off-peak):
    # unique runs = 2 x (2 x 3 + 2 x 3) = 24, not 2 x 4 combos x 6 scenarios = 48
    assert result.n_candidates == 8
    assert len(adapter.calls) == 24
    assert result.fitted_pre_obstruction == {"off_peak": 12.0, "peak": 30.0}


def test_parallel_workers_match_serial(ds):
    space = {"free_speed_mph": [9.0, 10.0, 11.0], "blockage_delay_s": [30.0, 40.0]}
    serial = calibrate(FakeAdapter(), ds, space, obstruction=OBSERVED)
    parallel = calibrate(FakeAdapter(), ds, space, obstruction=OBSERVED, workers=4)
    assert serial.params == parallel.params
    assert serial.rmse_mph == pytest.approx(parallel.rmse_mph)
    assert serial.simulated_mph == parallel.simulated_mph


def test_progress_callback(ds):
    seen = []
    calibrate(FakeAdapter(), ds, SPACE, obstruction=OBSERVED, progress=lambda i, n, runs: seen.append((i, n)))
    assert seen[-1] == (16, 16)


def test_params_for_period():
    from citylab.calibration import params_for

    p = {"a": 1.0, "b": 2.0, "b@peak": 3.0, "c@off_peak": 4.0}
    assert params_for(p, "peak") == {"a": 1.0, "b": 3.0}
    assert params_for(p, "off_peak") == {"a": 1.0, "b": 2.0, "c": 4.0}


def test_per_period_parameters_fit_separately(tmp_path):
    """Synthetic fixture with different free speeds per period is recovered."""
    import shutil

    d = tmp_path / "data"
    shutil.copytree(FIXTURE, d)
    path = d / "bus_speeds.csv"
    lines = path.read_text().splitlines()
    out = [lines[0]]
    for line in lines[1:]:
        f = line.split(",")
        if f[3] == "peak":
            f[4] = f"{float(f[4]) * 0.9:.4f}"  # peak generated with free speed 9 instead of 10
        out.append(",".join(f))
    path.write_text("\n".join(out) + "\n")
    ds2 = load_corridor_dataset(d, "SYN-1")
    space = {"free_speed_mph@peak": [9.0, 10.0], "free_speed_mph@off_peak": [9.0, 10.0], "blockage_delay_s": [40.0]}
    adapter = FakeAdapter()
    result = calibrate(adapter, ds2, space, obstruction=OBSERVED)
    assert result.params == {"free_speed_mph@peak": 9.0, "free_speed_mph@off_peak": 10.0, "blockage_delay_s": 40.0}
    assert result.rmse_mph < 1e-3
    # 2 peak values x 3 peak scenarios + 2 off-peak values x 3 off-peak scenarios
    assert len(adapter.calls) == 12
    assert all("free_speed_mph@peak" not in p for _, p in adapter.calls)
