"""SUMO input generation. These tests inspect XML only; SUMO is not run."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from citylab.adapters import SumoAdapter
from citylab.adapters.sumo_inputs import (
    ADDITIONAL_FILE,
    BLOCKER_VTYPE,
    CONFIG_FILE,
    ROUTES_FILE,
    SumoCorridorSpec,
    SumoSpecError,
    resolve_dwell,
    split_lane_id,
    write_inputs,
)
from citylab.scenario import Scenario

from fakes import synthetic_sumo_spec

PARAMS = {"blockage_duration_s": 45.0, "bus_dwell_s": 20.0}


def _scenario(**inputs) -> Scenario:
    return Scenario("SYN-1", "pre:2023-01:peak", inputs, seed=3)


def _write(tmp_path, scenario, params=PARAMS, **spec_overrides):
    spec = synthetic_sumo_spec(tmp_path, **spec_overrides)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    cfg = write_inputs(spec, scenario, params, run_dir)
    return run_dir, cfg


def test_writes_config_routes_and_additional(tmp_path):
    run_dir, cfg = _write(tmp_path, _scenario(bus_lane_violations_per_hour=36.0))
    assert cfg == run_dir / CONFIG_FILE

    conf = ET.parse(cfg).getroot()
    assert conf.find("input/net-file").get("value") == str((tmp_path / "synthetic.net.xml").resolve())
    assert conf.find("input/route-files").get("value") == str(run_dir / ROUTES_FILE)
    assert conf.find("input/additional-files").get("value") == str(run_dir / ADDITIONAL_FILE)
    assert conf.find("time/end").get("value") == "3600"
    assert conf.find("output/tripinfo-output").get("value") == str(run_dir / "tripinfo.xml")


def test_bus_route_file(tmp_path):
    run_dir, _ = _write(tmp_path, _scenario(), {"bus_dwell_s": 25.0, "bus_speed_factor": 0.9, "bus_sigma": 0.3})
    routes = ET.parse(run_dir / ROUTES_FILE).getroot()
    vtype = routes.find("vType")
    assert (vtype.get("id"), vtype.get("vClass")) == ("bus", "bus")
    assert vtype.get("speedFactor") == "0.9" and vtype.get("sigma") == "0.3"
    assert routes.find("route").get("edges") == "e1 e2"
    flow = routes.find("flow")
    assert flow.get("period") == "300"
    stops = flow.findall("stop")
    assert [s.get("busStop") for s in stops] == ["stop_a", "stop_b"]
    assert {s.get("duration") for s in stops} == {"25"}


def test_additional_bus_stops_and_obstructions(tmp_path):
    run_dir, _ = _write(tmp_path, _scenario(bus_lane_violations_per_hour=36.0))
    add = ET.parse(run_dir / ADDITIONAL_FILE).getroot()
    assert [b.get("id") for b in add.findall("busStop")] == ["stop_a", "stop_b"]
    assert add.find("vType").get("id") == BLOCKER_VTYPE
    flows = add.findall("flow")
    assert len(flows) == 2
    # 36/h split over 2 sites = 18/h per site = 0.005 per second
    assert {f.get("probability") for f in flows} == {"0.005"}
    first = flows[0]
    assert first.get("departLane") == "0"
    stop = first.find("stop")
    assert stop.get("lane") == "e1_0"
    assert stop.get("startPos") == "120"
    assert stop.get("duration") == "45"
    assert stop.get("parking") == "false"


def test_zero_obstruction_writes_no_blockers(tmp_path):
    run_dir, _ = _write(tmp_path, _scenario(bus_lane_violations_per_hour=0.0), {"bus_dwell_s": 20.0})
    add = ET.parse(run_dir / ADDITIONAL_FILE).getroot()
    assert add.findall("flow") == []
    assert add.findall("vType") == []


def test_dwell_resolution_order(tmp_path):
    spec = synthetic_sumo_spec(tmp_path, default_dwell_s=15.0)
    assert resolve_dwell(spec, _scenario(bus_dwell_s=30.0), {"bus_dwell_s": 20.0}) == 30.0
    assert resolve_dwell(spec, _scenario(), {"bus_dwell_s": 20.0}) == 20.0
    assert resolve_dwell(spec, _scenario(), {}) == 15.0
    with pytest.raises(SumoSpecError, match="no dwell time"):
        resolve_dwell(synthetic_sumo_spec(tmp_path), _scenario(), {})


@pytest.mark.parametrize(
    "inputs,params,overrides,match",
    [
        ({"bus_lane_violations_per_hour": 10.0}, {"bus_dwell_s": 20.0}, {}, "blockage_duration_s"),
        ({"bus_lane_violations_per_hour": 10.0}, PARAMS, {"blockage_sites": ()}, "no blockage_sites"),
        ({"bus_lane_violations_per_hour": -1.0}, PARAMS, {}, ">= 0"),
        ({"bus_lane_violations_per_hour": 1e7}, PARAMS, {}, "too high"),
        ({}, {**PARAMS, "free_speed_mph": 10.0}, {}, "unsupported"),
    ],
)
def test_invalid_scenarios(tmp_path, inputs, params, overrides, match):
    with pytest.raises(SumoSpecError, match=match):
        _write(tmp_path, _scenario(**inputs), params, **overrides)


def test_missing_net_file(tmp_path):
    spec = synthetic_sumo_spec(tmp_path, net_file=tmp_path / "missing.net.xml")
    with pytest.raises(SumoSpecError, match="not found"):
        write_inputs(spec, _scenario(), PARAMS, tmp_path)


@pytest.mark.parametrize(
    "overrides,match",
    [
        ({"bus_route_edges": ()}, "bus_route_edges"),
        ({"bus_headway_s": 0.0}, "headway"),
        ({"end_s": 0.0}, "end_s"),
        ({"drain_s": -1.0}, "drain_s"),
    ],
)
def test_spec_validation(tmp_path, overrides, match):
    with pytest.raises(SumoSpecError, match=match):
        synthetic_sumo_spec(tmp_path, **overrides)


def test_split_lane_id():
    assert split_lane_id("edge_12_3") == ("edge_12", 3)
    for bad in ("edge", "edge_x", "_0"):
        with pytest.raises(SumoSpecError):
            split_lane_id(bad)


def test_spec_from_json_resolves_relative_paths(tmp_path):
    (tmp_path / "net.xml").write_text("<net/>")
    path = tmp_path / "spec.json"
    path.write_text(json.dumps({
        "net_file": "net.xml",
        "bus_route_edges": ["a", "b"],
        "bus_stops": [{"id": "s1", "lane": "a_0", "start_pos": 1, "end_pos": 20}],
        "blockage_sites": [{"lane": "a_0", "pos": 40}],
        "bus_headway_s": 600,
        "background_route_files": ["bg.rou.xml"],
    }))
    spec = SumoCorridorSpec.from_json(path)
    assert spec.net_file == tmp_path / "net.xml"
    assert spec.background_route_files == (tmp_path / "bg.rou.xml",)
    assert spec.default_dwell_s is None


def test_spec_from_json_errors(tmp_path):
    path = tmp_path / "spec.json"
    path.write_text(json.dumps({"bus_route_edges": ["a"]}))
    with pytest.raises(SumoSpecError, match="invalid"):
        SumoCorridorSpec.from_json(path)
    with pytest.raises(SumoSpecError, match="cannot read"):
        SumoCorridorSpec.from_json(tmp_path / "nope.json")


def test_adapter_prepare_inputs_writes_into_run_dir(tmp_path):
    adapter = SumoAdapter(spec=synthetic_sumo_spec(tmp_path))
    run_dir = tmp_path / "r"
    run_dir.mkdir()
    cfg = adapter._prepare_inputs(_scenario(bus_lane_violations_per_hour=5.0), PARAMS, run_dir)
    assert sorted(p.name for p in run_dir.iterdir()) == sorted([CONFIG_FILE, ROUTES_FILE, ADDITIONAL_FILE])
    assert cfg.parent == run_dir


def test_drain_extends_simulation_not_flows(tmp_path):
    run_dir, cfg = _write(tmp_path, _scenario(bus_lane_violations_per_hour=36.0), drain_s=900.0)
    assert ET.parse(cfg).getroot().find("time/end").get("value") == "4500"
    assert ET.parse(run_dir / ROUTES_FILE).getroot().find("flow").get("end") == "3600"
    for f in ET.parse(run_dir / ADDITIONAL_FILE).getroot().findall("flow"):
        assert f.get("end") == "3600"


def test_headway_input_overrides_spec(tmp_path):
    run_dir, _ = _write(tmp_path, _scenario(bus_headway_s=240.0), {"bus_dwell_s": 20.0})
    assert ET.parse(run_dir / ROUTES_FILE).getroot().find("flow").get("period") == "240"
    other = tmp_path / "x"
    other.mkdir()
    with pytest.raises(SumoSpecError, match="bus_headway_s"):
        _write(other, _scenario(bus_headway_s=0.0), {"bus_dwell_s": 20.0})


def test_services_get_own_flows_and_stops(tmp_path):
    from citylab.adapters.sumo_inputs import BusService

    services = (BusService("ltd", ("stop_b",), 0.25), BusService("lcl", ("stop_b", "stop_a"), 0.75))
    run_dir, _ = _write(tmp_path, _scenario(bus_headway_s=200.0), {"bus_dwell_s": 20.0}, bus_services=services)
    flows = {f.get("id"): f for f in ET.parse(run_dir / ROUTES_FILE).getroot().findall("flow")}
    assert set(flows) == {"bus_ltd", "bus_lcl"}
    assert flows["bus_ltd"].get("period") == "800"  # 200 / 0.25
    assert flows["bus_lcl"].get("period") == "266.667"
    # stops follow corridor order, not the order given
    assert [s.get("busStop") for s in flows["bus_lcl"].findall("stop")] == ["stop_a", "stop_b"]


@pytest.mark.parametrize(
    "services,match",
    [
        ((("a", ("stop_a",), 0.5),), "sum to 1"),
        ((("a", ("nope",), 1.0),), "unknown stops"),
    ],
)
def test_service_validation(tmp_path, services, match):
    from citylab.adapters.sumo_inputs import BusService

    with pytest.raises(SumoSpecError, match=match):
        synthetic_sumo_spec(tmp_path, bus_services=tuple(BusService(*s) for s in services))


def test_weighted_blockage_sites(tmp_path):
    from citylab.adapters.sumo_inputs import BlockageSite

    sites = (BlockageSite("e1_0", 120.0, 3.0), BlockageSite("e2_0", 90.0, 1.0))
    run_dir, _ = _write(tmp_path, _scenario(bus_lane_violations_per_hour=36.0), blockage_sites=sites)
    probs = [f.get("probability") for f in ET.parse(run_dir / ADDITIONAL_FILE).getroot().findall("flow")]
    assert probs == ["0.0075", "0.0025"]  # 27/h and 9/h
    with pytest.raises(SumoSpecError, match="weight"):
        synthetic_sumo_spec(tmp_path, blockage_sites=(BlockageSite("e1_0", 1.0, 0.0),))


def test_background_traffic_flow(tmp_path):
    run_dir, _ = _write(
        tmp_path, _scenario(background_veh_per_hour=1000.0), {"bus_dwell_s": 20.0, "background_scale": 0.5}
    )
    root = ET.parse(run_dir / ROUTES_FILE).getroot()
    bg = [f for f in root.findall("flow") if f.get("id") == "background"]
    assert len(bg) == 1 and bg[0].get("vehsPerHour") == "500"
    assert root.find("route[@id='background_route']").get("edges") == "e1 e2"


def test_no_background_without_input(tmp_path):
    run_dir, _ = _write(tmp_path, _scenario(), {"bus_dwell_s": 20.0, "background_scale": 2.0})
    assert [f.get("id") for f in ET.parse(run_dir / ROUTES_FILE).getroot().findall("flow")] == ["bus_flow"]


def test_blockage_duration_mix(tmp_path):
    run_dir, _ = _write(
        tmp_path, _scenario(bus_lane_violations_per_hour=36.0), {"bus_dwell_s": 20.0},
        blockage_durations=((300.0, 0.25), (900.0, 0.75)),
    )
    flows = ET.parse(run_dir / ADDITIONAL_FILE).getroot().findall("flow")
    assert len(flows) == 4  # 2 sites x 2 classes
    first_site = [f for f in flows if f.get("id").startswith("blocker_0_")]
    assert [f.find("stop").get("duration") for f in first_site] == ["300", "900"]
    assert [f.get("probability") for f in first_site] == ["0.00125", "0.00375"]  # 18/h x 0.25, x 0.75


def test_duration_param_overrides_mix(tmp_path):
    run_dir, _ = _write(tmp_path, _scenario(bus_lane_violations_per_hour=36.0), PARAMS,
                        blockage_durations=((300.0, 1.0),))
    assert {f.find("stop").get("duration") for f in ET.parse(run_dir / ADDITIONAL_FILE).getroot().findall("flow")} == {"45"}


def test_duration_mix_validation(tmp_path):
    with pytest.raises(SumoSpecError, match="blockage_durations"):
        synthetic_sumo_spec(tmp_path, blockage_durations=((300.0, 0.5),))


def test_cross_street_flows_and_extra_additional(tmp_path):
    extra = tmp_path / "tls_offsets.add.xml"
    extra.write_text("<additional/>")
    run_dir, cfg = _write(
        tmp_path, _scenario(cross_street_veh_per_hour=200.0), {"bus_dwell_s": 20.0, "background_scale": 0.5},
        cross_routes=(("c1", "c2"),), additional_files=(extra,),
    )
    root = ET.parse(run_dir / ROUTES_FILE).getroot()
    cross = [f for f in root.findall("flow") if f.get("id") == "cross_0"]
    assert cross and cross[0].get("vehsPerHour") == "100"
    assert root.find("route[@id='cross_route_0']").get("edges") == "c1 c2"
    assert ET.parse(cfg).getroot().find("input/additional-files").get("value").endswith(str(extra.resolve()))


def test_dwell_index_scales_dwell(tmp_path):
    spec = synthetic_sumo_spec(tmp_path)
    assert resolve_dwell(spec, _scenario(dwell_index=1.2), {"bus_dwell_s": 50.0}) == pytest.approx(60.0)
    with pytest.raises(SumoSpecError, match="dwell_index"):
        resolve_dwell(spec, _scenario(dwell_index=0.0), {"bus_dwell_s": 50.0})


def test_loading_sites_flows(tmp_path):
    from citylab.adapters.sumo_inputs import LOADING_VTYPE, BlockageSite

    run_dir, _ = _write(
        tmp_path, _scenario(loading_events_per_hour=7.2, loading_duration_s=900.0), {"bus_dwell_s": 20.0},
        loading_sites=(BlockageSite("e2_0", 150.0),),
    )
    root = ET.parse(run_dir / ADDITIONAL_FILE).getroot()
    flows = [f for f in root.findall("flow") if f.get("type") == LOADING_VTYPE]
    assert len(flows) == 1 and flows[0].get("probability") == "0.002"
    assert flows[0].find("stop").get("duration") == "900"


def test_loading_rate_needs_sites(tmp_path):
    with pytest.raises(SumoSpecError, match="loading_sites"):
        _write(tmp_path, _scenario(loading_events_per_hour=5.0), {"bus_dwell_s": 20.0})


def test_explicit_events_common_random_numbers(tmp_path):
    from citylab.adapters.sumo_inputs import BlockageSite

    kw = dict(explicit_events=True, loading_sites=(BlockageSite("e2_0", 150.0),),
              blockage_durations=((300.0, 0.5), (900.0, 0.5)))

    def blockers(load, seed=3, sub="a"):
        d = tmp_path / f"{sub}{load}{seed}"
        d.mkdir()
        spec = synthetic_sumo_spec(tmp_path, **kw)
        write_inputs(spec, Scenario("SYN", "x", {"bus_lane_violations_per_hour": 20.0, "loading_events_per_hour": load}, seed),
                     {"bus_dwell_s": 20.0}, d)
        root = ET.parse(d / ADDITIONAL_FILE).getroot()
        vs = root.findall("vehicle")
        assert root.findall("flow") == []
        departs = [float(v.get("depart")) for v in vs]
        assert departs == sorted(departs)
        return ([(v.get("depart"), v.get("route"), v.find("stop").get("duration")) for v in vs if v.get("type") == "bus_lane_blocker"],
                sum(1 for v in vs if v.get("type") == "loading_vehicle"))

    b0, n0 = blockers(0.0)
    b8, n8 = blockers(8.0)
    assert b0 == b8 and b0  # same obstruction events whatever the loading rate
    assert n0 == 0 and n8 > 0
    b_other, _ = blockers(0.0, seed=4, sub="b")
    assert b_other != b0


def test_relative_run_dir_gives_absolute_paths_in_config(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    spec = synthetic_sumo_spec(tmp_path)
    Path("rel/run").mkdir(parents=True)
    cfg = write_inputs(spec, _scenario(), PARAMS, Path("rel/run"))
    conf = ET.parse(cfg).getroot()
    routes = conf.find("input/route-files").get("value").split(",")[0]
    assert Path(routes).is_absolute() and Path(routes).exists()
    assert Path(conf.find("output/tripinfo-output").get("value")).is_absolute()
