"""Building blocks for the stress-test demo (scripts/demo.py).

The demo shows one stress-test proposal as three simulation runs on the same
corridor, traffic level, use level, and seed:

- ``before``: no change (loading rate 0);
- ``after``: the proposed change;
- ``fix``: the candidate fix.

This module holds the parts that do not need SUMO, sumolib, or cairo, so
they can be tested anywhere: writing the run inputs, choosing the viewing
window, the corridor heading, the SUMO and sumo-gui commands, and counting
bus passages through the window. Network geometry is passed in as plain
coordinate lists; scripts/demo.py reads it from the network with sumolib.
"""

from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, Sequence

from citylab.adapters.sumo import SumoAdapter
from citylab.adapters.sumo_inputs import write_inputs
from citylab.scenario import LOADING_DURATION_INPUT, LOADING_RATE_INPUT, Scenario
from citylab.stress import TRAFFIC_PARAM, CurbChange

RUN_NAMES = ("before", "after", "fix")
EDGES_FILE = "edges.txt"
VIEW_FILE = "view.json"

Point = tuple[float, float]
Box = tuple[float, float, float, float]  # xmin, ymin, xmax, ymax


@dataclass(frozen=True)
class DemoRun:
    name: str
    run_dir: Path
    config: Path
    adapter: SumoAdapter
    level: float


def demo_params(params: Mapping[str, float], traffic_factor: float) -> dict[str, float]:
    """Calibrated parameters with general traffic scaled by ``traffic_factor``
    (the same rule as citylab.stress.stress_sweep)."""
    out = dict(params)
    out[TRAFFIC_PARAM] = out.get(TRAFFIC_PARAM, 1.0) * traffic_factor
    return out


def write_demo_runs(
    base: SumoAdapter,
    inputs: Mapping[str, float],
    params: Mapping[str, float],
    change: CurbChange,
    fix: CurbChange,
    level: float,
    seed: int,
    out_dir: Path,
    corridor_id: str = "demo",
) -> list[DemoRun]:
    """Write SUMO inputs for the before, after, and fix runs into ``out_dir/<name>/``.

    The after and fix runs use the adapter's curb-change mode, which draws
    obstruction and loading vehicles from separate random streams, so all
    three runs see the same ACE obstruction events for the seed. The before
    run uses the same mode with no loading, for the same reason.
    """
    out_dir = Path(out_dir)
    plan = (
        ("before", base.apply_curb_change(change), 0.0, change),
        ("after", base.apply_curb_change(change), float(level), change),
        ("fix", base.apply_curb_change(fix), float(level), fix),
    )
    runs = []
    for name, adapter, lv, ch in plan:
        d = out_dir / name
        d.mkdir(parents=True, exist_ok=True)
        run_inputs = {**inputs, LOADING_RATE_INPUT: lv, LOADING_DURATION_INPUT: ch.duration_s}
        config = write_inputs(adapter.spec, Scenario(corridor_id, name, run_inputs, seed), params, d)
        runs.append(DemoRun(name, d, config, adapter, lv))
    return runs


# ---------------------------------------------------------------- geometry
def bbox(points: Iterable[Point], margin: float) -> Box:
    pts = list(points)
    if not pts:
        raise ValueError("no points to frame")
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs) - margin, min(ys) - margin, max(xs) + margin, max(ys) + margin)


def _segment_hits_box(p: Point, q: Point, box: Box) -> bool:
    """Liang-Barsky clip test: does segment p-q touch the box?"""
    x0, y0, x1, y1 = box
    dx, dy = q[0] - p[0], q[1] - p[1]
    t0, t1 = 0.0, 1.0
    for pk, qk in ((-dx, p[0] - x0), (dx, x1 - p[0]), (-dy, p[1] - y0), (dy, y1 - p[1])):
        if pk == 0:
            if qk < 0:
                return False
            continue
        r = qk / pk
        if pk < 0:
            t0 = max(t0, r)
        else:
            t1 = min(t1, r)
        if t0 > t1:
            return False
    return True


def edges_in_box(edge_shapes: Mapping[str, Sequence[Point]], box: Box) -> list[str]:
    """Edges with any part inside ``box``, including edges that cross it
    without a shape point inside."""
    out = []
    for eid, shape in edge_shapes.items():
        if len(shape) == 1:
            hit = _segment_hits_box(shape[0], shape[0], box)
        else:
            hit = any(_segment_hits_box(p, q, box) for p, q in zip(shape, shape[1:]))
        if hit:
            out.append(eid)
    return sorted(out)


def corridor_heading(points: Sequence[Point]) -> float:
    """Bearing of the corridor axis in degrees clockwise from north, in [0, 180).

    Fitted as the principal axis of the given points (for example the site
    positions along the avenue), so the order of the points does not matter.
    """
    if len(points) < 2:
        raise ValueError("need at least two points for a heading")
    mx = sum(p[0] for p in points) / len(points)
    my = sum(p[1] for p in points) / len(points)
    sxx = sum((p[0] - mx) ** 2 for p in points)
    syy = sum((p[1] - my) ** 2 for p in points)
    sxy = sum((p[0] - mx) * (p[1] - my) for p in points)
    theta = 0.5 * math.atan2(2 * sxy, sxx - syy)  # angle from +x axis
    if sxx == 0 and syy == 0:
        raise ValueError("points coincide")
    bearing = (90.0 - math.degrees(theta)) % 180.0
    return bearing


def rotate_to_corridor(p: Point, heading_deg: float) -> Point:
    """Rotate network coordinates so the corridor axis becomes the y axis
    (north along the corridor is larger y)."""
    th = math.radians(heading_deg)
    c, s = math.cos(th), math.sin(th)
    x, y = p
    return (x * c - y * s, x * s + y * c)


@dataclass(frozen=True)
class View:
    box: Box
    edges: list[str]
    heading_deg: float
    center: Point
    change_points: list[Point]
    fix_points: list[Point]


def choose_view(
    change_points: Sequence[Point],
    fix_points: Sequence[Point],
    edge_shapes: Mapping[str, Sequence[Point]],
    margin: float = 90.0,
) -> View:
    """Viewing window: the change and fix sites plus ``margin`` metres, the
    edges that touch it, and the corridor heading from the change sites."""
    pts = list(change_points) + list(fix_points)
    box = bbox(pts, margin)
    heading = corridor_heading(change_points) if len(change_points) >= 2 else corridor_heading(pts)
    center = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
    return View(box, edges_in_box(edge_shapes, box), heading, center, list(change_points), list(fix_points))


def write_view(view: View, out_dir: Path, extra: Mapping | None = None) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / EDGES_FILE).write_text("\n".join(view.edges) + "\n")
    data = {"box": view.box, "edges": view.edges, "heading_deg": view.heading_deg, "center": view.center,
            "change_points": view.change_points, "fix_points": view.fix_points, **(extra or {})}
    path = out_dir / VIEW_FILE
    path.write_text(json.dumps(data, indent=1) + "\n")
    return path


# ---------------------------------------------------------------- commands
def fcd_command(run: DemoRun, edges_file: Path, seed: int) -> list[str]:
    """Headless SUMO command for one run, with per-second FCD output limited
    to the edges in ``edges_file``."""
    return run.adapter.build_command(run.config, run.run_dir / "tripinfo.xml", seed) + [
        "--fcd-output", str(run.run_dir / "fcd.xml"),
        "--fcd-output.filter-edges.input-file", str(edges_file),
        "--device.fcd.period", "1",
    ]


GUI_CHROME = (10, 186)
"""Pixels of a sumo-gui window not used for drawing (width, height): borders,
menu bar, and toolbars. Measured with sumo-gui 1.29 under XQuartz (a
1400x420 window draws 1390x234)."""


def unrotate(p: Point, heading_deg: float) -> Point:
    """Inverse of rotate_to_corridor."""
    th = math.radians(heading_deg)
    c, s = math.cos(th), math.sin(th)
    rx, ry = p
    return (rx * c + ry * s, -rx * s + ry * c)


def gui_viewport(view: View, net_box: Box, window: tuple[int, int], margin_along: float = 60.0,
                 margin_across: float = 40.0, chrome: tuple[int, int] = GUI_CHROME) -> dict[str, float]:
    """sumo-gui viewport (centre, zoom, rotation) that frames the change and fix sites.

    The view is rotated so the corridor runs left to right with north on the
    left (sumo-gui viewport angle = heading - 90). In sumo-gui, zoom 100 fits
    the network boundary into the drawing area; zoom scales the pixels per
    metre from there. Extents are measured in the rotated frame, so a
    diagonal corridor is framed tightly.
    """
    pts = [rotate_to_corridor(p, view.heading_deg) for p in view.change_points + view.fix_points]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    across = (max(xs) - min(xs)) + 2 * margin_across
    along = (max(ys) - min(ys)) + 2 * margin_along
    cx, cy = unrotate(((max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2), view.heading_deg)
    cw, ch = max(1, window[0] - chrome[0]), max(1, window[1] - chrome[1])
    nw, nh = net_box[2] - net_box[0], net_box[3] - net_box[1]
    scale100 = min(cw / nw, ch / nh)  # pixels per metre at zoom 100
    scale = min(cw / along, ch / across)  # pixels per metre that fit the frame
    return {"x": cx, "y": cy, "zoom": round(100.0 * scale / scale100, 1),
            "angle": round(view.heading_deg - 90.0, 2), "along_m": along, "across_m": across}


def write_gui_settings(path: Path, viewport: Mapping[str, float], delay_ms: float, snapshot: tuple[float, Path] | None = None) -> Path:
    if snapshot is not None:
        # sumo-gui resolves relative paths against the settings file's directory
        snapshot = (snapshot[0], Path(snapshot[1]).absolute())
    root = ET.Element("viewsettings")
    ET.SubElement(root, "scheme", name="real world")
    ET.SubElement(root, "delay", value=f"{delay_ms:g}")
    ET.SubElement(root, "viewport", zoom=f"{viewport['zoom']:g}", x=f"{viewport['x']:.2f}", y=f"{viewport['y']:.2f}",
                  angle=f"{viewport['angle']:g}")
    if snapshot is not None:
        ET.SubElement(root, "snapshot", time=f"{snapshot[0]:g}", file=str(snapshot[1]))
    ET.indent(root)
    ET.ElementTree(root).write(path, encoding="UTF-8", xml_declaration=True)
    return path


def gui_command(binary: str, run: DemoRun, settings: Path, seed: int, index: int,
                window: tuple[int, int], begin: float | None = None) -> list[str]:
    """sumo-gui command for one run; windows are stacked top to bottom by
    ``index``, starting below the macOS menu bar."""
    cmd = [binary, "-c", str(run.config), "--seed", str(seed), "-g", str(settings),
           "--window-size", f"{window[0]},{window[1]}", "--window-pos", f"0,{25 + index * (window[1] + 8)}",
           "--no-step-log", "true", "--no-warnings", "true"]
    if begin is not None:
        cmd += ["--breakpoints", f"{begin:g}"]
    return cmd


# ---------------------------------------------------------------- FCD
Frame = list[tuple[float, float, float, str, float, str]]  # x, y, angle, type, speed, id


def load_fcd(path: Path, t0: float, t1: float, step: float) -> dict[float, Frame]:
    """Vehicle states at t0, t0 + step, ..., t1 from an FCD file (streamed)."""
    want = set()
    t = t0
    while t <= t1 + 1e-6:
        want.add(round(t, 2))
        t += step
    frames: dict[float, Frame] = {}
    cur = None
    for ev, el in ET.iterparse(str(path), events=("start", "end")):
        if ev == "start" and el.tag == "timestep":
            tt = round(float(el.get("time")), 2)
            cur = tt if tt in want else None
            if cur is not None:
                frames[cur] = []
        elif ev == "end" and el.tag == "vehicle" and cur is not None:
            frames[cur].append((float(el.get("x")), float(el.get("y")), float(el.get("angle")),
                                el.get("type"), float(el.get("speed")), el.get("id")))
        elif ev == "end" and el.tag == "timestep":
            el.clear()
            if cur is not None and cur >= t1:
                break
    return frames


def bus_passages(frames: Mapping[float, Frame], inside, step: float, bus_type: str = "bus") -> list[tuple[float, float]]:
    """(first seen, last seen) for each bus seen inside the window.

    ``inside(x, y)`` says whether a network point is in the window. Buses
    already inside at the first frame or still inside at the last frame are
    left out, so every passage is complete.
    """
    if not frames:
        return []
    seen: dict[str, list[float]] = {}
    for t in sorted(frames):
        for x, y, _angle, typ, _speed, vid in frames[t]:
            if typ == bus_type and inside(x, y):
                a = seen.setdefault(vid, [t, t])
                a[1] = t
    first, last = min(frames), max(frames)
    return [(a, b) for a, b in seen.values() if a > first + step / 2 and b < last - step / 2]


def stress_series(stress: Mapping, key: str, traffic_factor: float) -> list[tuple[float, float]]:
    """(level, % change of p90 travel time per mile vs level 0) for one sweep."""
    rows = sorted((r for r in stress[key] if abs(r["traffic_factor"] - traffic_factor) < 1e-6), key=lambda r: r["level"])
    if not rows:
        raise ValueError(f"no {key} rows at traffic factor {traffic_factor}")
    base = rows[0]["p90_time_per_mile_s"]
    return [(r["level"], 100.0 * (r["p90_time_per_mile_s"] - base) / base) for r in rows]
