"""Demo building blocks (citylab.demo). No SUMO, sumolib, or cairo needed.

Networks and FCD here are SYNTHETIC.
"""

from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from citylab.adapters import SumoAdapter
from citylab.adapters.sumo_inputs import ADDITIONAL_FILE, BLOCKER_VTYPE, LOADING_VTYPE
from citylab.demo import (
    RUN_NAMES,
    bbox,
    bus_passages,
    choose_view,
    corridor_heading,
    demo_params,
    edges_in_box,
    fcd_command,
    gui_command,
    gui_viewport,
    load_fcd,
    rotate_to_corridor,
    stress_series,
    write_demo_runs,
    write_gui_settings,
    write_view,
)
from citylab.stress import CurbChange, CurbSite

from fakes import synthetic_sumo_spec

CHANGE = CurbChange("synthetic change", "", (CurbSite("e1_0", 100.0), CurbSite("e2_0", 200.0)), duration_s=300.0)
FIX = CurbChange("synthetic fix", "", (CurbSite("e2_0", 400.0),), duration_s=300.0)
INPUTS = {"bus_lane_violations_per_hour": 12.0, "bus_headway_s": 200.0}
PARAMS = {"bus_dwell_s": 20.0, "background_scale": 0.3}


# ---------------------------------------------------------------- input writing
def test_demo_params_scales_traffic_only():
    assert demo_params({"bus_dwell_s": 60.0, "background_scale": 0.3}, 3.33) == {
        "bus_dwell_s": 60.0, "background_scale": pytest.approx(0.999)}
    assert demo_params({"bus_dwell_s": 60.0}, 2.0)["background_scale"] == 2.0


def _runs(tmp_path, level=36.0, seed=0, out="runs"):
    from citylab.adapters.sumo_inputs import BlockageSite

    spec = synthetic_sumo_spec(tmp_path, blockage_durations=((600.0, 1.0),),
                               blockage_sites=(BlockageSite("e1_0", 50.0), BlockageSite("e2_0", 90.0)))
    return write_demo_runs(SumoAdapter(spec=spec), INPUTS, PARAMS, CHANGE, FIX, level, seed, tmp_path / out)


def _vehicles(run, vtype):
    root = ET.parse(run.run_dir / ADDITIONAL_FILE).getroot()
    return [(v.get("depart"), v.find("stop").get("lane")) for v in root.findall("vehicle") if v.get("type") == vtype]


def test_write_demo_runs_layout_and_levels(tmp_path):
    runs = _runs(tmp_path)
    assert [r.name for r in runs] == list(RUN_NAMES)
    for r in runs:
        assert r.run_dir == tmp_path / "runs" / r.name
        assert r.config.exists() and r.config.parent == r.run_dir
    assert [r.level for r in runs] == [0.0, 36.0, 36.0]


def test_write_demo_runs_loading_sites(tmp_path):
    before, after, fix = _runs(tmp_path)
    assert _vehicles(before, LOADING_VTYPE) == []
    after_lanes = {lane for _, lane in _vehicles(after, LOADING_VTYPE)}
    fix_lanes = {lane for _, lane in _vehicles(fix, LOADING_VTYPE)}
    assert after_lanes == {"e1_0", "e2_0"}
    assert fix_lanes == {"e2_0"}


def test_write_demo_runs_share_obstruction_events(tmp_path):
    """Common random numbers: the three runs see the same ACE obstructions."""
    before, after, fix = _runs(tmp_path)
    b = _vehicles(before, BLOCKER_VTYPE)
    assert b and b == _vehicles(after, BLOCKER_VTYPE) == _vehicles(fix, BLOCKER_VTYPE)
    other_seed = _runs(tmp_path, seed=1, out="seed1")
    assert _vehicles(other_seed[0], BLOCKER_VTYPE) != b


def test_write_demo_runs_relative_out_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from citylab.adapters.sumo_inputs import BlockageSite

    spec = synthetic_sumo_spec(tmp_path, blockage_durations=((600.0, 1.0),),
                               blockage_sites=(BlockageSite("e1_0", 50.0),))
    runs = write_demo_runs(SumoAdapter(spec=spec), INPUTS, PARAMS, CHANGE, FIX, 12.0, 0, Path("rel/demo"))
    routes = ET.parse(runs[0].config).getroot().find("input/route-files").get("value").split(",")[0]
    assert Path(routes).is_absolute() and Path(routes).exists()


def test_fcd_command(tmp_path):
    run = _runs(tmp_path)[1]
    cmd = fcd_command(run, tmp_path / "edges.txt", 7)
    assert cmd[cmd.index("--fcd-output") + 1] == str(run.run_dir / "fcd.xml")
    assert cmd[cmd.index("--fcd-output.filter-edges.input-file") + 1] == str(tmp_path / "edges.txt")
    assert cmd[cmd.index("--seed") + 1] == "7"
    assert cmd[cmd.index("-c") + 1] == str(run.config)


def test_gui_settings_and_command(tmp_path):
    run = _runs(tmp_path)[2]
    vp = {"x": 10.0, "y": 20.0, "zoom": 850.0, "angle": 62.3}
    path = write_gui_settings(tmp_path / "gui.xml", vp, 50, snapshot=(600, Path("rel/s.png")))
    root = ET.parse(path).getroot()
    assert root.find("viewport").attrib == {"zoom": "850", "x": "10.00", "y": "20.00", "angle": "62.3"}
    assert root.find("delay").get("value") == "50"
    assert root.find("snapshot").get("time") == "600"
    assert Path(root.find("snapshot").get("file")).is_absolute()  # sumo-gui resolves relative paths oddly
    cmd = gui_command("sumo-gui", run, path, 0, 2, (1400, 420))
    assert cmd[cmd.index("-g") + 1] == str(path)
    assert cmd[cmd.index("--window-pos") + 1] == f"0,{25 + 2 * (420 + 8)}"  # third window, stacked below the others
    assert cmd[cmd.index("--window-size") + 1] == "1400,420"


# ---------------------------------------------------------------- window selection
EDGES = {
    "inside": [(10.0, 10.0), (20.0, 10.0)],
    "crossing": [(-100.0, 15.0), (100.0, 15.0)],  # no shape point inside the box
    "outside": [(200.0, 200.0), (300.0, 200.0)],
    "touching": [(50.0, -10.0), (50.0, 0.0)],  # ends on the box edge
    "single_point": [(5.0, 5.0)],
}


def test_bbox_margin():
    assert bbox([(0, 0), (10, 20)], 5) == (-5, -5, 15, 25)
    with pytest.raises(ValueError):
        bbox([], 1)


def test_edges_in_box_includes_crossing_edges():
    assert edges_in_box(EDGES, (0.0, 0.0, 50.0, 50.0)) == ["crossing", "inside", "single_point", "touching"]


def test_corridor_heading_bearing():
    # points along a line 30 degrees east of north
    pts = [(math.sin(math.radians(30)) * d, math.cos(math.radians(30)) * d) for d in (0, 50, 120, 300)]
    assert corridor_heading(pts) == pytest.approx(30.0)
    assert corridor_heading(list(reversed(pts))) == pytest.approx(30.0)  # order does not matter
    assert corridor_heading([(0, 0), (10, 0)]) == pytest.approx(90.0)
    with pytest.raises(ValueError):
        corridor_heading([(1, 1)])


def test_rotate_to_corridor_puts_axis_on_y():
    h = 28.0
    p = (math.sin(math.radians(h)) * 100, math.cos(math.radians(h)) * 100)
    x, y = rotate_to_corridor(p, h)
    assert x == pytest.approx(0.0, abs=1e-9) and y == pytest.approx(100.0)


def test_choose_view():
    change = [(math.sin(math.radians(28)) * d, math.cos(math.radians(28)) * d) for d in (0, 100, 200)]
    fix = [(60.0, 50.0)]
    edges = {"corridor": [change[0], change[-1]], "cross": [(60.0, 0.0), (60.0, 100.0)], "far": [(5000.0, 0.0), (5001.0, 0.0)]}
    v = choose_view(change, fix, edges, margin=20)
    assert v.heading_deg == pytest.approx(28.0)
    assert v.edges == ["corridor", "cross"]
    xs = [p[0] for p in change + fix]
    assert v.box[0] == pytest.approx(min(xs) - 20) and v.box[2] == pytest.approx(max(xs) + 20)
    assert v.center == pytest.approx(((v.box[0] + v.box[2]) / 2, (v.box[1] + v.box[3]) / 2))


def test_write_view(tmp_path):
    v = choose_view([(0, 0), (0, 100)], [(30, 50)], EDGES, margin=10)
    path = write_view(v, tmp_path, {"level": 36})
    data = json.loads(path.read_text())
    assert data["level"] == 36 and data["edges"] == v.edges
    assert (tmp_path / "edges.txt").read_text().split() == v.edges


def test_gui_viewport_rotation_and_zoom():
    # north-south corridor: rotate by -90 so it runs left to right (north on the left)
    v = choose_view([(0, 0), (0, 1000)], [(40, 500)], {}, margin=10)
    net = (-5000, -5000, 5000, 5000)
    vp = gui_viewport(v, net, (1400, 420), chrome=(0, 0))
    assert vp["angle"] == pytest.approx(-90.0)
    assert (vp["x"], vp["y"]) == pytest.approx((20.0, 500.0))
    # zoom 100 fits the 10 km net into 420 px (0.042 px/m); the frame (1120 m along x 120 m across)
    # is width-limited at 1400 / 1120 = 1.25 px/m, about 29.8x
    assert vp["along_m"] == pytest.approx(1120) and vp["across_m"] == pytest.approx(120)
    assert vp["zoom"] == pytest.approx(100 * 1.25 / 0.042, rel=1e-3)
    smaller = choose_view([(0, 0), (0, 200)], [(40, 100)], {}, margin=10)
    assert gui_viewport(smaller, net, (1400, 420), chrome=(0, 0))["zoom"] > vp["zoom"]


def test_gui_viewport_diagonal_corridor_frames_tightly():
    h = 28.0
    along = [(math.sin(math.radians(h)) * d, math.cos(math.radians(h)) * d) for d in (0, 450, 900)]
    v = choose_view(along, [], {}, margin=10)
    vp = gui_viewport(v, (0, 0, 4000, 5000), (1400, 420))
    assert vp["angle"] == pytest.approx(h - 90)
    assert vp["along_m"] == pytest.approx(900 + 120)  # rotated extent, not the axis-aligned box
    assert vp["across_m"] == pytest.approx(80, abs=1e-6)
    # centre maps back to the middle of the corridor
    assert (vp["x"], vp["y"]) == pytest.approx(along[1], abs=1e-6)


def test_unrotate_inverts_rotation():
    from citylab.demo import unrotate

    p = (123.4, -56.7)
    assert unrotate(rotate_to_corridor(p, 28.0), 28.0) == pytest.approx(p)


# ---------------------------------------------------------------- FCD and chart
def _fcd(tmp_path):
    rows = []
    for t in range(0, 11):
        vs = []
        if 2 <= t <= 6:
            vs.append(f'<vehicle id="b1" x="{t}" y="0" angle="90" type="bus" speed="1"/>')
        if 0 <= t <= 4:
            vs.append(f'<vehicle id="b0" x="{t}" y="0" angle="90" type="bus" speed="1"/>')  # inside at the first frame
        if 8 <= t <= 10:
            vs.append(f'<vehicle id="b2" x="{t}" y="0" angle="90" type="bus" speed="1"/>')  # still inside at the end
        vs.append(f'<vehicle id="c{t}" x="{t}" y="0" angle="90" type="background" speed="5"/>')
        rows.append(f'<timestep time="{t:.2f}">' + "".join(vs) + "</timestep>")
    p = tmp_path / "fcd.xml"
    p.write_text("<fcd-export>" + "".join(rows) + "</fcd-export>")
    return p


def test_load_fcd_samples_frames(tmp_path):
    frames = load_fcd(_fcd(tmp_path), 0, 10, 2)
    assert sorted(frames) == [0, 2, 4, 6, 8, 10]
    assert {r[5] for r in frames[2]} == {"b1", "b0", "c2"}


def test_bus_passages_complete_only(tmp_path):
    frames = load_fcd(_fcd(tmp_path), 0, 10, 1)
    passages = bus_passages(frames, lambda x, y: True, 1)
    assert passages == [(2.0, 6.0)]
    # narrower window: b1 is inside only at t 2 (a complete passage); b0 is inside at the first frame
    assert bus_passages(frames, lambda x, y: x < 3, 1) == [(2.0, 2.0)]
    assert bus_passages({}, lambda x, y: True, 1) == []


def test_stress_series():
    stress = {"rows_change": [
        {"traffic_factor": 3.33, "level": 12.0, "p90_time_per_mile_s": 120.0},
        {"traffic_factor": 3.33, "level": 0.0, "p90_time_per_mile_s": 100.0},
        {"traffic_factor": 1.0, "level": 0.0, "p90_time_per_mile_s": 50.0},
    ]}
    assert stress_series(stress, "rows_change", 3.33) == [(0.0, 0.0), (12.0, pytest.approx(20.0))]
    with pytest.raises(ValueError):
        stress_series(stress, "rows_change", 2.0)


# ---------------------------------------------------------------- video layout helpers
def test_fmt_mmss():
    from citylab.demo import fmt_delta_mmss, fmt_mmss

    assert fmt_mmss(419) == "6:59" and fmt_mmss(59.6) == "1:00" and fmt_mmss(0) == "0:00"
    assert fmt_delta_mmss(215) == "+3:35" and fmt_delta_mmss(-12) == "-0:12"


def test_schematic_mapping():
    from citylab.demo import Schematic

    s = Schematic(left=100, top=50, y_north=1000, x_ref=-10, scale=2.0, exaggeration=3.0)
    assert s.to_px(-10, 1000) == (100, 50)  # north-west corner
    assert s.to_px(-10, 900) == (300, 50)  # 100 m further south is 200 px right
    assert s.to_px(0, 1000) == (100, 110)  # 10 m east is 10 * 2 * 3 px down
    # southbound (rel bearing 180) points right; eastbound (90) points down
    assert s.direction_px(180) == pytest.approx(0.0, abs=1e-9)
    assert s.direction_px(90) == pytest.approx(math.pi / 2)
    assert s.direction_px(0) == pytest.approx(math.pi)


def test_schematic_stroke_width():
    from citylab.demo import Schematic

    s = Schematic(left=0, top=0, y_north=0, x_ref=0, scale=2.0, exaggeration=3.0)
    assert s.stroke_width((0, 0), (0, 50), 3.2) == pytest.approx(3.2 * 2 * 3)  # along the avenue
    assert s.stroke_width((0, 0), (40, 2), 3.2) == pytest.approx(3.2 * 2)  # a cross street


def test_schematic_two_part_across_scale():
    from citylab.demo import Schematic

    s = Schematic(left=0, top=0, y_north=0, x_ref=0, scale=2.0, exaggeration=3.0, x_break=10, outer=0.5)
    assert s.to_px(10, 0)[1] == pytest.approx(60)  # avenue band: 10 m * 2 * 3
    assert s.to_px(30, 0)[1] == pytest.approx(60 + 20)  # beyond the break: 20 m * 2 * 0.5
    assert s.stroke_width((5, 0), (5, 50), 3.0) == pytest.approx(18)  # avenue lane, exaggerated
    assert s.stroke_width((20, 0), (20, 50), 3.0) == pytest.approx(3)  # lane along the corridor beyond the break
    # fit: width-limited vs height-limited
    assert Schematic.fit(1000, 1000, 500, 10, 10, 3, 0.5) == pytest.approx(2.0)
    assert Schematic.fit(1000, 70, 500, 10, 10, 3, 0.5) == pytest.approx(2.0)
    assert Schematic.fit(1000, 35, 500, 10, 10, 3, 0.5) == pytest.approx(1.0)


def test_find_x_display_prefers_newest_working_socket(tmp_path):
    import os
    import time

    from citylab.demo import find_x_display

    for n in ("X0", "X1", "X7"):
        (tmp_path / n).write_text("")
    os.utime(tmp_path / "X0", (time.time() - 100, time.time() - 100))
    os.utime(tmp_path / "X1", (time.time(), time.time()))
    os.utime(tmp_path / "X7", (time.time() - 50, time.time() - 50))
    assert find_x_display(tmp_path, probe=lambda d: True) == ":1"  # newest
    assert find_x_display(tmp_path, probe=lambda d: d != ":1") == ":7"  # newest that answers
    assert find_x_display(tmp_path, probe=lambda d: False) is None
    assert find_x_display(tmp_path / "missing", probe=lambda d: True) is None


def test_gui_settings_vehicle_colors(tmp_path):
    path = write_gui_settings(tmp_path / "g.xml", {"x": 0, "y": 0, "zoom": 100, "angle": 0}, 0)
    veh = ET.parse(path).getroot().find("scheme/vehicles")
    assert veh.get("vehicleMode") == "0" and veh.get("vehicle_exaggeration") == "1.5"
