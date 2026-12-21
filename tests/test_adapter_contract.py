"""Every SimulatorAdapter must satisfy the same contract."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from citylab.adapters import SimulatorAdapter, SimulatorError, SimulatorUnavailableError, SumoAdapter
from citylab.adapters.sumo import parse_tripinfo
from citylab.scenario import Scenario, SimulationResult

from fakes import FakeAdapter

FIXTURES = Path(__file__).parent / "fixtures"
TRIPINFO = FIXTURES / "tripinfo_synthetic.xml"
PARAMS = {"free_speed_mph": 10.0, "blockage_delay_s": 30.0}
SCENARIO = Scenario("TEST", "pre", {"bus_lane_violations_per_hour": 6.0}, seed=1)


def _mocked_sumo(monkeypatch, tmp_path) -> SumoAdapter:
    """SumoAdapter with every SUMO touchpoint replaced; no SUMO needed."""
    adapter = SumoAdapter(sumo_config=tmp_path / "corridor.sumocfg", work_dir=tmp_path)
    monkeypatch.setattr(adapter, "is_available", lambda: True)
    monkeypatch.setattr(adapter, "_prepare_inputs", lambda s, p, d: [d / "blockages.add.xml"])

    def fake_invoke(cmd):
        out = Path(cmd[cmd.index("--tripinfo-output") + 1])
        shutil.copy(TRIPINFO, out)

    monkeypatch.setattr(adapter, "_invoke", fake_invoke)
    return adapter


@pytest.fixture(params=["fake", "sumo_mocked"])
def adapter(request, monkeypatch, tmp_path) -> SimulatorAdapter:
    if request.param == "fake":
        return FakeAdapter()
    return _mocked_sumo(monkeypatch, tmp_path)


def test_run_returns_valid_result(adapter):
    result = adapter.run(SCENARIO, PARAMS)
    assert isinstance(result, SimulationResult)
    assert result.mean_bus_speed_mph > 0
    assert result.n_bus_trips >= 1


def test_run_is_deterministic(adapter):
    assert adapter.run(SCENARIO, PARAMS) == adapter.run(SCENARIO, PARAMS)


def test_is_subclass_and_named(adapter):
    assert isinstance(adapter, SimulatorAdapter)
    assert adapter.name not in ("", "abstract")


@pytest.mark.parametrize(
    "make",
    [lambda tmp: FakeAdapter(available=False), lambda tmp: SumoAdapter(sumo_config=None)],
    ids=["fake", "sumo"],
)
def test_unavailable_backend_raises(make, tmp_path):
    a = make(tmp_path)
    assert not a.is_available()
    with pytest.raises(SimulatorUnavailableError):
        a.run(SCENARIO, PARAMS)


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


def test_parse_tripinfo_bad_file_raises(tmp_path):
    bad = tmp_path / "bad.xml"
    bad.write_text("<not closed")
    with pytest.raises(SimulatorError):
        parse_tripinfo(bad, ["bus"])


def test_build_command(tmp_path):
    a = SumoAdapter(sumo_config=tmp_path / "c.sumocfg")
    cmd = a.build_command([tmp_path / "a.xml", tmp_path / "b.xml"], tmp_path / "t.xml", seed=7)
    assert cmd[0] == "sumo"
    assert cmd[cmd.index("-c") + 1] == str(tmp_path / "c.sumocfg")
    assert cmd[cmd.index("--seed") + 1] == "7"
    assert cmd[cmd.index("--additional-files") + 1] == f"{tmp_path / 'a.xml'},{tmp_path / 'b.xml'}"


def test_prepare_inputs_is_todo(tmp_path):
    a = SumoAdapter(sumo_config=tmp_path / "c.sumocfg")
    with pytest.raises(NotImplementedError):
        a._prepare_inputs(SCENARIO, PARAMS, tmp_path)


def test_invoke_nonzero_exit_raises(tmp_path):
    a = SumoAdapter(sumo_config=tmp_path / "c.sumocfg")
    with pytest.raises(SimulatorError):
        a._invoke(["python3", "-c", "import sys; sys.exit(3)"])
