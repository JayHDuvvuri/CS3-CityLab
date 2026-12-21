"""Runs real SUMO on a tiny generated network. Skipped when SUMO is not installed.

The network is SYNTHETIC: a straight 1 km road built from node and edge
files, not a real street.
"""

from __future__ import annotations

import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from citylab.adapters import SumoAdapter
from citylab.adapters.sumo_inputs import BLOCKER_VTYPE, BlockageSite, BusStopSpec, SumoCorridorSpec, write_inputs
from citylab.scenario import Scenario
from citylab.sumo_env import find_binary

SUMO = find_binary("sumo")
NETCONVERT = find_binary("netconvert")
pytestmark = pytest.mark.skipif(SUMO is None or NETCONVERT is None, reason="SUMO not installed")

PARAMS = {"bus_dwell_s": 20.0, "blockage_duration_s": 120.0}


def _net(tmp_path: Path, lanes: int) -> Path:
    nod = tmp_path / "n.nod.xml"
    edg = tmp_path / "n.edg.xml"
    nod.write_text(
        '<nodes><node id="a" x="0" y="0"/><node id="b" x="500" y="0"/><node id="c" x="1000" y="0"/></nodes>'
    )
    edg.write_text(
        f'<edges><edge id="e1" from="a" to="b" numLanes="{lanes}" speed="13.9"/>'
        f'<edge id="e2" from="b" to="c" numLanes="{lanes}" speed="13.9"/></edges>'
    )
    net = tmp_path / f"n{lanes}.net.xml"
    subprocess.run(
        [NETCONVERT, "--node-files", str(nod), "--edge-files", str(edg), "-o", str(net), "--no-warnings"],
        check=True, capture_output=True,
    )
    return net


def _spec(tmp_path: Path, lanes: int) -> SumoCorridorSpec:
    return SumoCorridorSpec(
        net_file=_net(tmp_path, lanes),
        bus_route_edges=("e1", "e2"),
        bus_stops=(BusStopSpec("s1", "e2_0", 400.0, 420.0),),
        blockage_sites=(BlockageSite("e1_0", 250.0), BlockageSite("e2_0", 200.0)),
        bus_headway_s=120.0,
        end_s=1800.0,
        drain_s=900.0,
    )


def _run(spec, rate, tmp_path, name):
    adapter = SumoAdapter(spec=spec, work_dir=tmp_path)
    return adapter.run(Scenario("SYN", name, {"bus_lane_violations_per_hour": rate}, seed=1), PARAMS)


def test_sumo_runs_and_tripinfo_is_read(tmp_path):
    result = _run(_spec(tmp_path, 1), 0.0, tmp_path, "free")
    assert result.n_bus_trips == 15  # 1800 s / 120 s headway
    # 1 km at <= 13.9 m/s plus a 20 s stop: speed must be below free flow
    assert 0 < result.mean_bus_speed_mph < 13.9 * 3600 / 1609.344
    assert result.metadata["total_distance_m"] == pytest.approx(15 * 1000.0, rel=0.02)


def test_blockers_stand_in_lane_zero(tmp_path):
    spec = _spec(tmp_path, 2)
    run_dir = tmp_path / "fcd"
    run_dir.mkdir()
    cfg = write_inputs(spec, Scenario("SYN", "fcd", {"bus_lane_violations_per_hour": 60.0}, seed=1), PARAMS, run_dir)
    fcd = run_dir / "fcd.xml"
    subprocess.run([SUMO, "-c", str(cfg), "--fcd-output", str(fcd), "--seed", "1", "--no-step-log", "true"],
                   check=True, capture_output=True)
    stopped = {}
    for v in ET.parse(fcd).getroot().iter("vehicle"):
        if v.get("type") == BLOCKER_VTYPE and float(v.get("speed")) == 0.0:
            stopped.setdefault(v.get("id"), set()).add((v.get("lane"), round(float(v.get("pos")), 1)))
    assert stopped, "no blocker ever stood still"
    for positions in stopped.values():
        (lane, _pos), = positions  # one fixed position per blocker
        assert lane.endswith("_0")


def test_obstruction_slows_buses_on_single_lane(tmp_path):
    spec = _spec(tmp_path, 1)
    free = _run(spec, 0.0, tmp_path, "free")
    blocked = _run(spec, 30.0, tmp_path, "blocked")
    assert blocked.mean_bus_speed_mph < free.mean_bus_speed_mph * 0.9


def test_obstruction_has_little_effect_when_buses_can_pass_in_empty_lane(tmp_path):
    """Documents the M2/M4 Phase 4 finding: with a free adjacent lane and no
    general traffic, buses change lanes around blockers at almost no cost."""
    spec = _spec(tmp_path, 2)
    free = _run(spec, 0.0, tmp_path, "free")
    blocked = _run(spec, 30.0, tmp_path, "blocked")
    assert blocked.mean_bus_speed_mph == pytest.approx(free.mean_bus_speed_mph, rel=0.05)


def test_obstruction_slows_buses_when_passing_lane_has_traffic(tmp_path):
    """With general traffic in lane 1, passing a blocker costs time."""
    spec = _spec(tmp_path, 2)
    adapter = SumoAdapter(spec=spec, work_dir=tmp_path)
    inputs = {"background_veh_per_hour": 900.0}
    free = adapter.run(Scenario("SYN", "f", {**inputs, "bus_lane_violations_per_hour": 0.0}, seed=1), PARAMS)
    blocked = adapter.run(Scenario("SYN", "b", {**inputs, "bus_lane_violations_per_hour": 30.0}, seed=1), PARAMS)
    assert blocked.mean_bus_speed_mph < free.mean_bus_speed_mph


def test_stress_sweep_with_diagnostics_on_single_lane(tmp_path):
    from citylab.stress import CurbChange, CurbSite, explain, find_thresholds, stress_sweep

    spec = _spec(tmp_path, 1)
    adapter = SumoAdapter(spec=spec, work_dir=tmp_path, diagnostics=True)
    change = CurbChange("synthetic loading zone", "test", (CurbSite("e2_0", 300.0),), duration_s=300.0)
    rows = stress_sweep(adapter, Scenario("SYN", "s", {"bus_lane_violations_per_hour": 0.0}), PARAMS, change,
                        levels=(4, 12), seeds=(1, 2), workers=4)
    assert [r.level for r in rows] == [0.0, 4.0, 12.0]
    assert rows[-1].mean_speed_mph < rows[0].mean_speed_mph
    diag = rows[-1].diagnostics
    assert "e2" in diag["edges"] and diag["loading_edges"] == ["e2"]
    (th,) = find_thresholds(rows)
    out = explain(rows, th, change)
    assert out["summary"]
    if th.first_failing_level is not None:
        assert out["chain"] and out["deltas"][0]["edge"] == "e2"
