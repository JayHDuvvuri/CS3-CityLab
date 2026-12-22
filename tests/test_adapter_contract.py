"""Every SimulatorAdapter must satisfy the same contract."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from citylab.adapters import SimulatorAdapter, SimulatorError, SimulatorUnavailableError, SumoAdapter
from citylab.adapters.sumo_inputs import CONFIG_FILE
from citylab.adapters.sumo import parse_tripinfo
from citylab.scenario import Scenario, SimulationResult

from fakes import FakeAdapter, synthetic_sumo_spec

FIXTURES = Path(__file__).parent / "fixtures"
TRIPINFO = FIXTURES / "tripinfo_synthetic.xml"
# Union of what the fake and SUMO need; each fixture filters to what it accepts.
FAKE_PARAMS = {"free_speed_mph": 10.0, "blockage_delay_s": 30.0}
SUMO_PARAMS = {"blockage_duration_s": 30.0, "bus_dwell_s": 20.0}
SCENARIO = Scenario("TEST", "pre", {"bus_lane_violations_per_hour": 6.0}, seed=1)


def _mocked_sumo(monkeypatch, tmp_path) -> SumoAdapter:
    """SumoAdapter that writes real input files but never invokes SUMO."""
    adapter = SumoAdapter(spec=synthetic_sumo_spec(tmp_path), work_dir=tmp_path)
    monkeypatch.setattr(adapter, "is_available", lambda: True)

    def fake_invoke(cmd):
        config = Path(cmd[cmd.index("-c") + 1])
        assert config.name == CONFIG_FILE and config.is_file()
        out = Path(cmd[cmd.index("--tripinfo-output") + 1])
        shutil.copy(TRIPINFO, out)

    monkeypatch.setattr(adapter, "_invoke", fake_invoke)
    return adapter


@pytest.fixture(params=["fake", "sumo_mocked"])
def adapter_and_params(request, monkeypatch, tmp_path) -> tuple[SimulatorAdapter, dict]:
    if request.param == "fake":
        return FakeAdapter(), FAKE_PARAMS
    return _mocked_sumo(monkeypatch, tmp_path), SUMO_PARAMS


def test_run_returns_valid_result(adapter_and_params):
    adapter, params = adapter_and_params
    result = adapter.run(SCENARIO, params)
    assert isinstance(result, SimulationResult)
    assert result.mean_bus_speed_mph > 0
    assert result.n_bus_trips >= 1


def test_run_is_deterministic(adapter_and_params):
    adapter, params = adapter_and_params
    assert adapter.run(SCENARIO, params) == adapter.run(SCENARIO, params)


def test_is_subclass_and_named(adapter_and_params):
    adapter, _ = adapter_and_params
    assert isinstance(adapter, SimulatorAdapter)
    assert adapter.name not in ("", "abstract")


@pytest.mark.parametrize(
    "make",
    [lambda tmp: FakeAdapter(available=False), lambda tmp: SumoAdapter(spec=None)],
    ids=["fake", "sumo"],
)
def test_unavailable_backend_raises(make, tmp_path):
    a = make(tmp_path)
    assert not a.is_available()
    with pytest.raises(SimulatorUnavailableError):
        a.run(SCENARIO, FAKE_PARAMS)


def test_abstract_adapter_cannot_be_instantiated():
    with pytest.raises(TypeError):
        SimulatorAdapter()  # type: ignore[abstract]


@pytest.mark.parametrize("speed,trips", [(0.0, 5), (-1.0, 5), (float("nan"), 5), (5.0, 0)])
def test_check_result_rejects_invalid(speed, trips):
    with pytest.raises(SimulatorError):
        SimulatorAdapter.check_result(SimulationResult(speed, trips))


# --- SUMO-specific pieces that run without SUMO ---


def test_parse_tripinfo_distance_weighted_bus_only():
    result = parse_tripinfo(TRIPINFO, ["bus"])
    # buses: 3 miles in 1440 s -> 7.5 mph; car and zero-length bus ignored
    assert result.n_bus_trips == 2
    assert result.mean_bus_speed_mph == pytest.approx(7.5)


def test_parse_tripinfo_no_buses_raises():
    with pytest.raises(SimulatorError):
        parse_tripinfo(TRIPINFO, ["tram"])


def test_deliveries_served_counts_only_loading_vehicles_that_got_in(tmp_path):
    from citylab.adapters.sumo import deliveries_served_per_hour

    path = tmp_path / "t.xml"
    path.write_text('<tripinfos><tripinfo vType="loading_vehicle" depart="10"/><tripinfo vType="bus" depart="10"/>'
                    '<tripinfo vType="loading_vehicle" depart="1700"/><tripinfo vType="loading_vehicle" depart="1900"/></tripinfos>')
    assert deliveries_served_per_hour(path, 0, 1800) == 4.0


def test_parse_tripinfo_bad_file_raises(tmp_path):
    bad = tmp_path / "bad.xml"
    bad.write_text("<not closed")
    with pytest.raises(SimulatorError):
        parse_tripinfo(bad, ["bus"])


def test_build_command(tmp_path):
    a = SumoAdapter(spec=synthetic_sumo_spec(tmp_path))
    cmd = a.build_command(tmp_path / "c.sumocfg", tmp_path / "t.xml", seed=7)
    assert Path(cmd[0]).name == "sumo"
    assert cmd[cmd.index("-c") + 1] == str(tmp_path / "c.sumocfg")
    assert cmd[cmd.index("--tripinfo-output") + 1] == str(tmp_path / "t.xml")
    assert cmd[cmd.index("--seed") + 1] == "7"


def test_invoke_nonzero_exit_raises(tmp_path):
    a = SumoAdapter(spec=synthetic_sumo_spec(tmp_path))
    with pytest.raises(SimulatorError):
        a._invoke(["python3", "-c", "import sys; sys.exit(3)"])


def test_sumo_run_dirs_removed_unless_kept(monkeypatch, tmp_path):
    adapter = _mocked_sumo(monkeypatch, tmp_path)
    adapter.run(SCENARIO, SUMO_PARAMS)
    assert not list(tmp_path.glob("citylab_sumo_*"))
    adapter.keep_run_dirs = True
    adapter.run(SCENARIO, SUMO_PARAMS)
    assert len(list(tmp_path.glob("citylab_sumo_*"))) == 1
