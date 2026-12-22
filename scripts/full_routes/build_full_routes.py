#!/usr/bin/env python3
"""Build the full-route M2/M4 models: one SUMO model per route and timepoint pair.

Usage:
    .venv/bin/python scripts/full_routes/build_full_routes.py segments   # config/full_routes_m2_m4.json
    .venv/bin/python scripts/full_routes/build_full_routes.py network    # data/sumo/full/<segment>/
    .venv/bin/python scripts/full_routes/build_full_routes.py data       # data/ace_m2_m4_full/

Differences from the midtown segments (scripts/sumo/build_segments.py), which
are defined by one street name:

- Segments are timepoint pairs from the MTA segment speed datasets, per route
  and direction. Pairs are grouped across stop-id and name changes (shared
  stop ids, normalized names, or one shared end with the other within 200 m)
  and kept when at least 7 of the 9 pre months
  and 7 of the 9 post months have data. Terminal loops whose pairs change
  during the window are therefore excluded.
- The bus path follows the GTFS shape between the two timepoint stops: shape
  points every 100 m are snapped to direction-consistent bus edges and joined
  with bus shortest paths (see map_route).
- NYC DOT bus lanes (ycrg-ses3, all of Manhattan) are matched to path edges by
  geometry (within 15 m of the centerline, same street axis) and by DOT's
  travel direction (NB/SB/EB/WB) against the edge heading on the Manhattan
  grid, then
  applied as a lane-permission patch; each network is rebuilt from plain files
  so lane connections respect the patch.
- Violations are those recorded by the segment's route whose previous-stop id
  is one of the route's GTFS stops in the segment.
- General traffic and cross-street volumes use the 5 Av NYC DOT counts as a
  proxy on every segment (no usable recent counts exist on most of these
  streets); background_scale is fitted per segment.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts/sumo"))
from citylab.sumo_env import ensure_sumo_home, find_binary  # noqa: E402

PY = sys.executable
RAW = ROOT / "data/raw"
CONFIG = ROOT / "config/full_routes_m2_m4.json"
SUMO_FULL = ROOT / "data/sumo/full"
DATA_OUT = ROOT / "data/ace_m2_m4_full"
# Analysis windows (docs/decisions.md section 2): five matched months each.
# Segment selection (derive_segments) still uses the 9-month availability rule.
PRE = ["2024-08", "2024-09", "2024-10", "2024-11", "2024-12"]
SELECT_PRE = PRE + ["2025-01", "2025-02", "2025-03", "2025-04"]
POST = ["2025-08", "2025-09", "2025-10", "2025-11", "2025-12"]
SELECT_POST = POST + ["2026-01", "2026-02", "2026-03", "2026-04"]
MIN_MONTHS = 7
BUFFER_DEG = 0.004  # about 400 m
HIGHWAYS = "^(motorway|trunk|primary|secondary|tertiary|unclassified|residential)(_link)?$"
STOP_LEN_M = 20.0
BLOCKER_LEN_M = 6.5
MIN_SITE_EDGE_M = 40.0
FLOOR_WEIGHT = 0.5
M_LAT, M_LON = 111_000.0, 84_200.0


def run(cmd, **kw):
    print("+", " ".join(str(c) for c in cmd), file=sys.stderr)
    return subprocess.run([str(c) for c in cmd], check=True, cwd=ROOT, **kw)


def norm(name: str) -> str:
    n = name.upper()
    n = re.sub(r"\s*/\s*", "/", n)
    n = re.sub(r"\bEAST\b", "E", n)
    n = re.sub(r"\bWEST\b", "W", n)
    n = re.sub(r"\bAVE?\b", "AV", n)
    n = re.sub(r"\bBLVD\b", "BL", n)
    n = re.sub(r"\bPKWY\b|\bPARKWAY\b", "PY", n)
    n = n.replace("CENTRAL PARK NORTH", "CENTRAL PK N").replace("FORT WASHINGTON", "FT WASHINGTON")
    return re.sub(r"\s+", " ", n).strip()


# ---------------------------------------------------------------- segments
def derive_segments() -> dict:
    files = ["segment_speeds_2023_2024_58t6-89vi.csv", "segment_speeds_2025_on_kufs-yh3x.csv"]
    groups: list[dict] = []
    for f in files:
        for r in csv.DictReader((RAW / f).open()):
            m = f"{int(r['year']):04d}-{int(r['month']):02d}"
            key_names = (norm(r["timepoint_stop_name"]), norm(r["next_timepoint_stop_name"]))
            ids = (r["timepoint_stop_id"], r["next_timepoint_stop_id"])
            a_ll = (float(r["timepoint_stop_latitude"]), float(r["timepoint_stop_longitude"]))
            b_ll = (float(r["next_timepoint_stop_latitude"]), float(r["next_timepoint_stop_longitude"]))
            g = next((g for g in groups if g["route"] == r["route_id"] and g["direction"] == r["direction"]
                      and (ids in g["ids"] or key_names in g["names"] or same_pair(g, ids, a_ll, b_ll))), None)
            if g is None:
                g = {"route": r["route_id"], "direction": r["direction"], "ids": set(), "names": set(),
                     "months": set(), "dist": [], "order": int(r["stop_order"]), "last": {}}
                groups.append(g)
            g["ids"].add(ids)
            g["names"].add(key_names)
            g.setdefault("ends", {}).setdefault(ids, (a_ll, b_ll))
            g["months"].add(m)
            g["dist"].append(float(r["road_distance"]))
            if m >= g["last"].get("month", ""):
                g["last"] = {"month": m, "ids": ids, "names": (r["timepoint_stop_name"], r["next_timepoint_stop_name"]),
                             "from": (float(r["timepoint_stop_latitude"]), float(r["timepoint_stop_longitude"])),
                             "to": (float(r["next_timepoint_stop_latitude"]), float(r["next_timepoint_stop_longitude"]))}
    segs, excluded = [], []
    for g in sorted(groups, key=lambda g: (g["route"], g["direction"], g["order"])):
        npre, npost = len(g["months"] & set(SELECT_PRE)), len(g["months"] & set(SELECT_POST))
        entry = {"route": g["route"], "direction": g["direction"], "from_name": g["last"]["names"][0],
                 "to_name": g["last"]["names"][1], "pre_months": npre, "post_months": npost}
        if npre < MIN_MONTHS or npost < MIN_MONTHS:
            excluded.append(entry)
            continue
        i = sum(1 for s in segs if s["route"] == g["route"] and s["direction"] == g["direction"]) + 1
        segs.append({**entry, "id": f"{g['route']}_{g['direction']}_{i:02d}",
                     "timepoint_pairs": sorted(map(list, g["ids"])),
                     "from_stop": g["last"]["ids"][0], "to_stop": g["last"]["ids"][1],
                     "from_latlon": g["last"]["from"], "to_latlon": g["last"]["to"],
                     "road_distance_mi": round(sum(g["dist"]) / len(g["dist"]), 3)})
    return {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "pre_months": SELECT_PRE, "post_months": SELECT_POST, "min_months": MIN_MONTHS,
            "segments": segs, "excluded": excluded}


def same_pair(g: dict, ids: tuple[str, str], a_ll, b_ll, tol_m: float = 200.0) -> bool:
    """Same timepoint pair under a timepoint change: one end shared and the
    other end within ``tol_m`` (about one block), e.g. M2's Madison pair moving
    its end from E 57 St to E 58 St in 2024-08."""
    for (ga, gb), (ga_ll, gb_ll) in g.get("ends", {}).items():
        if ids[0] == ga and dist_m(b_ll, gb_ll) <= tol_m:
            return True
        if ids[1] == gb and dist_m(a_ll, ga_ll) <= tol_m:
            return True
    return False


# ---------------------------------------------------------------- GTFS
def load_gtfs():
    g = RAW / "gtfs/manhattan"
    stops = {r["stop_id"]: r for r in csv.DictReader((g / "stops.txt").open())}
    weekday = {r["service_id"] for r in csv.DictReader((g / "calendar.txt").open())
               if all(r[d] == "1" for d in ("monday", "tuesday", "wednesday", "thursday", "friday"))}
    trips = {r["trip_id"]: r for r in csv.DictReader((g / "trips.txt").open())
             if r["route_id"] in ("M2", "M4") and r["service_id"] in weekday}
    seqs = defaultdict(list)
    for r in csv.DictReader((g / "stop_times.txt").open()):
        if r["trip_id"] in trips:
            seqs[r["trip_id"]].append((int(r["stop_sequence"]), r["stop_id"], r["arrival_time"]))
    for v in seqs.values():
        v.sort()
    shapes = defaultdict(list)
    for r in csv.DictReader((g / "shapes.txt").open()):
        shapes[r["shape_id"]].append((int(r["shape_pt_sequence"]), float(r["shape_pt_lat"]), float(r["shape_pt_lon"])))
    for v in shapes.values():
        v.sort()
    return stops, trips, seqs, shapes


def dist_m(a, b):
    return math.hypot((a[0] - b[0]) * M_LAT, (a[1] - b[1]) * M_LON)


def segment_gtfs(seg, stops, trips, seqs):
    """Trips of the segment's route serving the segment, as stop runs between the two timepoints."""
    a_ll, b_ll = tuple(seg["from_latlon"]), tuple(seg["to_latlon"])
    runs = []
    for tid, seq in seqs.items():
        t = trips[tid]
        if t["route_id"] != seg["route"]:
            continue
        lls = [(float(stops[s]["stop_lat"]), float(stops[s]["stop_lon"])) for _, s, _ in seq]
        ia = min(range(len(seq)), key=lambda i: dist_m(lls[i], a_ll))
        ib = min(range(len(seq)), key=lambda i: dist_m(lls[i], b_ll))
        if dist_m(lls[ia], a_ll) > 60 or dist_m(lls[ib], b_ll) > 60 or ib <= ia:
            continue
        runs.append((tid, [s for _, s, _ in seq[ia:ib + 1]], seq[ia][2]))
    return runs


# ---------------------------------------------------------------- network
def fetch_osm(bbox, out: Path):
    if out.exists() and out.stat().st_size > 0:
        return
    q = f'[out:xml][timeout:300];(way["highway"~"{HIGHWAYS}"]({bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]}););(._;>;);out meta;'
    out.parent.mkdir(parents=True, exist_ok=True)
    (out.parent / "full_query.overpassql").write_text(q + "\n")
    data = urllib.parse.urlencode({"data": q}).encode()
    import time
    for attempt in range(6):
        try:
            req = urllib.request.Request("https://overpass-api.de/api/interpreter", data=data,
                                         headers={"User-Agent": "citylab-osm-extract/0.1"})
            with urllib.request.urlopen(req, timeout=600) as resp:
                out.write_bytes(resp.read())
            (out.parent / "full_downloaded_at.txt").write_text(datetime.now(timezone.utc).isoformat(timespec="seconds") + "\n")
            return
        except Exception as exc:  # noqa: BLE001
            print(f"overpass attempt {attempt + 1}: {exc}", file=sys.stderr)
            time.sleep(30)
    raise SystemExit("could not download the OSM extract")


def fetch_dot_manhattan(out: Path):
    if out.exists() and out.stat().st_size > 0:
        return
    url = "https://data.cityofnewyork.us/resource/ycrg-ses3.json?" + urllib.parse.urlencode(
        {"$where": "boro='Manhattan' OR boro='MANHATTAN' OR boro='1'", "$limit": 50000})
    with urllib.request.urlopen(url, timeout=300) as resp:
        data = resp.read()
    rows = json.loads(data)
    if not rows:  # boro coding differs: fetch all and keep everything (small dataset)
        with urllib.request.urlopen("https://data.cityofnewyork.us/resource/ycrg-ses3.json?$limit=50000", timeout=300) as resp:
            data = resp.read()
    out.write_bytes(data)


def heading(p, q):
    return math.degrees(math.atan2((q[1] - p[1]) * M_LON, (q[0] - p[0]) * M_LAT)) % 360


MANHATTAN_GRID_NORTH = 29.0  # bearing of Manhattan's avenues, degrees east of true north


def grid_direction(bearing: float) -> str:
    """NB/EB/SB/WB of a bearing relative to the Manhattan street grid (90 degree sectors)."""
    r = (bearing - MANHATTAN_GRID_NORTH) % 360
    return ["NB", "EB", "SB", "WB"][int(((r + 45) % 360) // 90)]


def dot_lines(dot_rows):
    """Each Manhattan DOT row as (lines of (lat, lon), lane_type1, lane_width, hours, direction)."""
    out = []
    for r in dot_rows:
        if r.get("boro") not in ("MAN", "Manhattan", "MANHATTAN", "1"):
            continue
        geom = r.get("the_geom") or {}
        coords = geom.get("coordinates") or []
        lines = coords if geom.get("type") == "MultiLineString" else [coords]
        lines = [[(c[1], c[0]) for c in ln] for ln in lines if ln and isinstance(ln[0], list)]
        if lines:
            out.append((lines, r.get("lane_type1") or "", r.get("lane_width") or "Single", r.get("hours") or "",
                        r.get("direction") or ""))
    return out


def network(cfg):
    home = ensure_sumo_home()
    netconvert = find_binary("netconvert")
    if home is None or netconvert is None:
        raise SystemExit("SUMO not found")
    os.environ["PATH"] = str(Path(netconvert).parent) + os.pathsep + os.environ["PATH"]
    sys.path.insert(0, os.path.join(str(home), "tools"))
    import sumolib
    from check_network import Geo

    stops, trips, seqs, shapes = load_gtfs()
    segs = cfg["segments"]
    lats = [ll[0] for s in segs for ll in (s["from_latlon"], s["to_latlon"])]
    lons = [ll[1] for s in segs for ll in (s["from_latlon"], s["to_latlon"])]
    for s in segs:
        for tid, run_, _ in segment_gtfs(s, stops, trips, seqs)[:1]:
            for _, la, lo in shapes[trips[tid]["shape_id"]]:
                lats.append(la)
                lons.append(lo)
    bbox = [round(min(lats) - BUFFER_DEG, 4), round(min(lons) - BUFFER_DEG, 4),
            round(max(lats) + BUFFER_DEG, 4), round(max(lons) + BUFFER_DEG, 4)]
    osm = RAW / "osm/m2_m4_full.osm"
    fetch_osm(bbox, osm)
    dot_path = RAW / "nycdot/bus_lanes_manhattan_ycrg-ses3.json"
    fetch_dot_manhattan(dot_path)
    dots = dot_lines(json.loads(dot_path.read_text()))

    base_dir = SUMO_FULL / "base"
    run(["scripts/sumo/build_network.sh", osm, base_dir, "base", "--tls.cycle.time", "90"])
    osm_nodes = {n.get("id"): (float(n.get("lat")), float(n.get("lon")))
                 for n in __import__("xml.etree.ElementTree", fromlist=["x"]).parse(osm).getroot().iter("node")}
    base_net = sumolib.net.readNet(str(base_dir / "base.net.xml"))
    geo = Geo(base_net, osm_nodes)
    info_all = {}

    for seg in segs:
        sid = seg["id"]
        out = SUMO_FULL / sid
        out.mkdir(parents=True, exist_ok=True)
        runs = segment_gtfs(seg, stops, trips, seqs)
        if not runs:
            info_all[sid] = {"status": "excluded", "reason": "no GTFS trip serves both timepoints"}
            continue
        shape_counts = Counter(trips[t]["shape_id"] for t, _, _ in runs)
        tid = next(t for t, _, _ in runs if trips[t]["shape_id"] == shape_counts.most_common(1)[0][0])
        run_stops = next(r for t, r, _ in runs if t == tid)
        pts = [(la, lo) for _, la, lo in shapes[trips[tid]["shape_id"]]]
        a = (float(stops[run_stops[0]]["stop_lat"]), float(stops[run_stops[0]]["stop_lon"]))
        b = (float(stops[run_stops[-1]]["stop_lat"]), float(stops[run_stops[-1]]["stop_lon"]))
        ia = min(range(len(pts)), key=lambda i: dist_m(pts[i], a))
        ib = min(range(ia, len(pts)), key=lambda i: dist_m(pts[i], b))
        trace_ll = pts[max(0, ia - 1):ib + 2]
        sl = [p[0] for p in trace_ll]
        so = [p[1] for p in trace_ll]
        cut = [min(so) - BUFFER_DEG, min(sl) - BUFFER_DEG, max(so) + BUFFER_DEG, max(sl) + BUFFER_DEG]
        seg_base = out / "cut.net.xml"
        run([netconvert, "-s", base_dir / "base.net.xml", "--keep-edges.in-geo-boundary",
             ",".join(f"{c:.6f}" for c in cut), "-o", seg_base, "--no-warnings"], stdout=subprocess.DEVNULL)
        net = sumolib.net.readNet(str(seg_base))
        trace = [to_xy(geo, la, lo, base_net, net) for la, lo in trace_ll]
        route = map_route(sumolib, net, trace)
        if not route:
            info_all[sid] = {"status": "excluded", "reason": "shape could not be map-matched"}
            continue

        # DOT bus lanes on the route
        patch_root = []
        lane_log = []
        for eid in route:
            e = net.getEdge(eid)
            shp = [geo_ll(geo, base_net, net, p) for p in e.getShape()]
            hd = heading(shp[0], shp[-1])
            edge_dir = grid_direction(hd)
            best = None
            for lines, kind, width, hours, ddir in dots:
                if ddir != edge_dir:
                    continue
                for ln in lines:
                    for p, q in zip(ln, ln[1:]):
                        # same street axis (DOT lines follow the centerline in either orientation)
                        diff = abs(((heading(p, q) - hd) + 180) % 360 - 180)
                        if min(diff, 180 - diff) > 35:
                            continue
                        d = min(seg_point_dist(x, p, q) for x in (shp[len(shp) // 2], shp[0], shp[-1]))
                        if d <= 15 and (best is None or d < best[0]):
                            best = (d, kind, width, hours)
            n_lanes = e.getLaneNumber()
            if best is None or n_lanes < 2:
                lane_log.append([eid, n_lanes, 0, None])
                continue
            n_bus = min(2 if best[2] == "Double" else 1, n_lanes - 1)
            patch_root.append((eid, n_bus))
            lane_log.append([eid, n_lanes, n_bus, f"{best[1]} {best[2]} {best[3]}"])
        patch = out / "bus_lanes.edg.xml"
        with patch.open("w") as fh:
            fh.write('<?xml version="1.0" encoding="UTF-8"?>\n<edges>\n')
            for eid, n_bus in patch_root:
                fh.write(f'  <edge id="{eid}">' + "".join(f'<lane index="{i}" allow="bus"/>' for i in range(n_bus)) + "</edge>\n")
            fh.write("</edges>\n")
        run([netconvert, "-s", seg_base, "--plain-output-prefix", out / "plain", "--no-warnings"], stdout=subprocess.DEVNULL)
        cnet = out / "corridor.net.xml"
        run([netconvert, "--node-files", out / "plain.nod.xml", "--edge-files", f"{out / 'plain.edg.xml'},{patch}",
             "--type-files", out / "plain.typ.xml", "--tls.cycle.time", "90", "--output.street-names", "true",
             "--no-turnarounds", "true", "--no-warnings", "-o", cnet], stdout=subprocess.DEVNULL)
        net = sumolib.net.readNet(str(cnet))
        # keep the matched route on the patched network; only fill gaps where a
        # direct bus connection was lost
        fixed = [route[0]]
        for nxt in route[1:]:
            a, b = net.getEdge(fixed[-1]), net.getEdge(nxt)
            conns = a.getOutgoing().get(b, [])
            if any(c.getFromLane().allows("bus") and c.getToLane().allows("bus") for c in conns):
                fixed.append(nxt)
                continue
            path, _ = net.getShortestPath(a, b, vClass="bus")
            if not path:
                fixed = []
                break
            fixed.extend(e.getID() for e in path[1:])
        if not fixed:
            info_all[sid] = {"status": "excluded", "reason": "no bus path on the patched network"}
            continue
        route = fixed
        car_ok = all(any(c.getFromLane().allows("passenger") and c.getToLane().allows("passenger")
                         for c in net.getEdge(x).getOutgoing().get(net.getEdge(y), []))
                     for x, y in zip(route, route[1:]))

        # stops, services
        runs_in = Counter()
        for t, rs, t0 in runs:
            if 7 <= int(t0.split(":")[0]) < 19:
                runs_in[tuple(rs)] += 1
        all_stop_ids = sorted({s for rs in runs_in for s in rs}, key=lambda s: min(
            (rs.index(s) for rs in runs_in if s in rs)))
        pos_in_route = {eid: i for i, eid in enumerate(route)}
        stop_specs, sides = [], []
        for s_id in all_stop_ids:
            la, lo = float(stops[s_id]["stop_lat"]), float(stops[s_id]["stop_lon"])
            x, y = to_xy(geo, la, lo, base_net, net)
            best = None
            for eid in route:
                lane = net.getEdge(eid).getLane(0)
                pos, d = sumolib.geomhelper.polygonOffsetAndDistanceToPoint((x, y), lane.getShape())
                if pos < 0:
                    continue
                if best is None or d < best[2]:
                    best = (eid, pos, d)
            if best is None:
                continue
            e = net.getEdge(best[0])
            sides.append(side(e, x, y))
            length = e.getLane(0).getLength()
            end = max(min(best[1], length), min(STOP_LEN_M, length))
            stop_specs.append({"id": s_id, "lane": f"{best[0]}_0", "edge": best[0],
                               "start_pos": round(max(0.0, end - STOP_LEN_M), 2), "end_pos": round(end, 2),
                               "lat": la, "lon": lo, "snap_m": round(best[2], 1)})
        stop_specs.sort(key=lambda s: (pos_in_route[s["edge"]], s["end_pos"]))
        known = {s["id"] for s in stop_specs}
        total = sum(runs_in.values())
        services = []
        for i, (rs, n) in enumerate(runs_in.most_common()):
            ids = [s for s in rs if s in known]
            if ids:
                services.append({"id": f"{seg['route']}_{i}", "stop_ids": ids, "share": n / total, "trips": n})
        tot = sum(s["share"] for s in services)
        for s in services:
            s["share"] = round(s["share"] / tot, 6)
        services[-1]["share"] = round(1 - sum(s["share"] for s in services[:-1]), 6)

        ratio = sum(net.getEdge(e).getLength() for e in route) / (seg["road_distance_mi"] * 1609.344)
        if not 0.65 <= ratio <= 1.3:
            info_all[sid] = {"status": "excluded",
                             "reason": f"path length is {ratio:.2f} x the MTA road distance (terminal loop or wrong path)"}
            continue
        info_all[sid] = {"status": "built", "route_edges": len(route), "route_length_m": round(sum(net.getEdge(e).getLength() for e in route), 1),
                         "stops": len(stop_specs), "stops_right_side": sides.count("right"), "stops_left_side": sides.count("left"),
                         "bus_lane_edges": len(patch_root), "car_connected": car_ok, "lanes": lane_log,
                         "services": [{k: s[k] for k in ("id", "trips", "share")} for s in services],
                         "shape_id": trips[tid]["shape_id"]}
        json.dump({"route": route, "stops": stop_specs, "services": services, "car_ok": car_ok},
                  (out / "build_stage.json").open("w"))
        # tls offsets for the bus direction
        (out / "progression.rou.xml").write_text(
            '<routes><vType id="car" vClass="bus"/>'
            f'<route id="r" edges="{" ".join(route)}"/><vehicle id="v0" type="car" route="r" depart="0"/></routes>\n')
        try:
            run([PY, Path(home) / "tools/tlsCoordinator.py", "-n", cnet, "-r", out / "progression.rou.xml",
                 "-o", out / "tls_offsets.add.xml"], stdout=subprocess.DEVNULL)
            info_all[sid]["tls_offsets"] = True
        except subprocess.CalledProcessError:
            info_all[sid]["tls_offsets"] = False
        print(f"built {sid}: {info_all[sid]['route_edges']} edges, {len(stop_specs)} stops, "
              f"{len(patch_root)} bus-lane edges, car_ok={car_ok}", file=sys.stderr)
    (SUMO_FULL / "build_info.json").write_text(json.dumps({"bbox": bbox, "segments": info_all}, indent=1) + "\n")


def to_xy(geo, lat, lon, base_net, net):
    """lat/lon -> x/y of ``net``. Cut networks keep the base projection but may shift the offset."""
    a, b, c = geo.lat
    d, e, f = geo.lon
    det = a * e - b * d
    x = ((lat - c) * e - b * (lon - f)) / det
    y = (a * (lon - f) - d * (lat - c)) / det
    bo = base_net.getLocationOffset()
    no = net.getLocationOffset()
    return x - bo[0] + no[0], y - bo[1] + no[1]


def geo_ll(geo, base_net, net, p):
    bo = base_net.getLocationOffset()
    no = net.getLocationOffset()
    return geo((p[0] + bo[0] - no[0], p[1] + bo[1] - no[1]))


def seg_point_dist(x, p, q):
    px, py = x[1] * M_LON, x[0] * M_LAT
    ax, ay, bx, by = p[1] * M_LON, p[0] * M_LAT, q[1] * M_LON, q[0] * M_LAT
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy or 1e-9
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def side(edge, x, y):
    shp = edge.getShape()
    best = None
    for (x1, y1), (x2, y2) in zip(shp, shp[1:]):
        dx, dy = x2 - x1, y2 - y1
        L2 = dx * dx + dy * dy or 1e-9
        t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / L2))
        d = math.hypot(x - x1 - t * dx, y - y1 - t * dy)
        cross = dx * (y - y1) - dy * (x - x1)
        if best is None or d < best[0]:
            best = (d, "left" if cross > 0 else "right")
    return best[1]


def map_route(sumolib, net, trace):
    """Bus path following a shape given in network x/y.

    The shape is resampled every 100 m; each point is snapped to the nearest
    edge within 25 m whose direction agrees with the local shape direction
    (within 45 degrees) and allows buses, with an 8 m penalty for unnamed
    edges (ramps, service roads). Consecutive snapped edges are joined with bus
    shortest paths. A join longer than 4 times the straight-line distance plus
    300 m means the point snapped to the wrong road (for example the other
    level at a viaduct); that waypoint is skipped. More than 3 skipped
    waypoints in a row, or no path, rejects the segment.
    """
    pts = resample(trace, 100.0)
    snapped = []
    for k, (x, y) in enumerate(pts):
        a = pts[max(0, k - 1)]
        b = pts[min(len(pts) - 1, k + 1)]
        hd = math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) % 360
        best = None
        for e, d in net.getNeighboringEdges(x, y, 25.0):
            if not e.allows("bus") or e.getFunction() == "internal":
                continue
            shp = e.getShape()
            pos, _ = sumolib.geomhelper.polygonOffsetAndDistanceToPoint((x, y), shp)
            p1 = sumolib.geomhelper.positionAtShapeOffset(shp, max(0.0, pos - 5))
            p2 = sumolib.geomhelper.positionAtShapeOffset(shp, min(e.getLength(), pos + 5))
            ehd = math.degrees(math.atan2(p2[0] - p1[0], p2[1] - p1[1])) % 360
            if abs(((ehd - hd) + 180) % 360 - 180) > 45:
                continue
            score = d + (8.0 if not e.getName() else 0.0)
            if best is None or score < best[1]:
                best = (e, score)
        if best is not None and (not snapped or snapped[-1][0].getID() != best[0].getID()):
            snapped.append((best[0], (x, y)))
    if len(snapped) < 2:
        return []
    full = [snapped[0][0].getID()]
    last_xy = snapped[0][1]
    skipped = 0
    for eb, pb in snapped[1:]:
        a = net.getEdge(full[-1])
        if eb.getID() == a.getID():
            continue
        if eb in a.getOutgoing():
            full.append(eb.getID())
            last_xy, skipped = pb, 0
            continue
        path, _ = net.getShortestPath(a, eb, vClass="bus")
        length = sum(e.getLength() for e in path[1:-1]) if path else None
        if path is None or length > 4 * math.hypot(pb[0] - last_xy[0], pb[1] - last_xy[1]) + 300:
            skipped += 1
            if skipped > 3:
                return []
            continue
        full.extend(e.getID() for e in path[1:])
        last_xy, skipped = pb, 0
    return full


def resample(trace, step):
    out = [trace[0]]
    carry = 0.0
    for (x1, y1), (x2, y2) in zip(trace, trace[1:]):
        L = math.hypot(x2 - x1, y2 - y1)
        t = step - carry
        while t <= L:
            out.append((x1 + (x2 - x1) * t / L, y1 + (y2 - y1) * t / L))
            t += step
        carry = (carry + L) % step
    out.append(trace[-1])
    return out


# ---------------------------------------------------------------- specs + data
def specs_and_data(cfg):
    """Corridor specs (sites, durations, cross routes) and the loader CSVs."""
    home = ensure_sumo_home()
    sys.path.insert(0, os.path.join(str(home), "tools"))
    import sumolib
    from build_ace_dataset import background_volume, ridership_by_period
    from citylab.data.ace_build import PERIOD_HOURS, month_period_hours, period_of, write_csv
    from citylab.data.loader import _load_corridors
    from citylab.scenario import (BACKGROUND_INPUT, CROSS_STREET_INPUT, DWELL_INDEX_INPUT, HEADWAY_INPUT,
                                  OBSTRUCTION_INPUT)

    manifest = json.loads((RAW / "manifest.json").read_text())
    files = {f["dataset_id"]: f for f in manifest["files"]}
    stamp = {k: v["downloaded_at"][:10] for k, v in files.items()}
    template = ROOT / "tests/fixtures/ace_m2_m4_template.csv"
    (base_corr,) = _load_corridors(template)
    with template.open() as fh:
        trow = next(csv.DictReader(fh))
    cam, enf = base_corr.camera_start, base_corr.enforcement_start
    seg_rows = list(csv.DictReader((RAW / files["58t6-89vi"]["file"]).open())) + \
        list(csv.DictReader((RAW / files["kufs-yh3x"]["file"]).open()))
    viol = list(csv.DictReader((RAW / files["kh8p-hcbm"]["file"]).open()))
    rides = ridership_by_period(RAW / files["kv7t-n8in+gxb3-akrn"]["file"])
    atr = RAW / files["7ym2-wayt"]["file"]
    avenue = [("5 AVENUE", "East 61 Street"), ("5 AVENUE", "East 52 Street"), ("5 AVENUE", "East 35 Street")]
    bg, bg_src = background_volume(atr, avenue, stamp["7ym2-wayt"])
    cross, cross_src = background_volume(atr, [("WEST 53 STREET", "5 Avenue")], stamp["7ym2-wayt"])
    bg_src += " (5 Av proxy)"
    cross_src += " (proxy)"
    seg_src = {"2024": f"data.ny.gov 58t6-89vi downloaded {stamp['58t6-89vi']}",
               "2025": f"data.ny.gov kufs-yh3x downloaded {stamp['kufs-yh3x']}",
               "2026": f"data.ny.gov kufs-yh3x downloaded {stamp['kufs-yh3x']}"}
    binfo = json.loads((SUMO_FULL / "build_info.json").read_text())["segments"]
    months = PRE + POST
    corridor_rows, speed_rows, input_rows, dropped = [], [], [], []
    for seg in cfg["segments"]:
        sid = seg["id"]
        if binfo.get(sid, {}).get("status") != "built":
            continue
        out = SUMO_FULL / sid
        stage = json.loads((out / "build_stage.json").read_text())
        net = sumolib.net.readNet(str(out / "corridor.net.xml"))
        route = stage["route"]
        stops = stage["stops"]
        stop_ids = {s["id"] for s in stops}
        pairs = {tuple(p) for p in seg["timepoint_pairs"]}
        # violations: this route, previous stop in the segment, technical issues excluded
        vs = [r for r in viol if r["bus_route_id"] == seg["route"] and r["stop_id"] in stop_ids
              and r["violation_status"] != "TECHNICAL ISSUE/OTHER"]
        post_v = [r for r in vs if r["first_occurrence"][:7] in POST]
        # sites
        pos_in_route = {e: i for i, e in enumerate(route)}
        stop_edges = {s["edge"] for s in stops}
        sites = []
        for s in stops:
            if s["start_pos"] >= BLOCKER_LEN_M + 1:
                sites.append({"kind": "stop", "stop_id": s["id"], "lane": s["lane"], "pos": round(s["start_pos"] - BLOCKER_LEN_M - 1, 2)})
            elif pos_in_route[s["edge"]] > 0:
                prev = net.getEdge(route[pos_in_route[s["edge"]] - 1]).getLane(0)
                if prev.getLength() >= BLOCKER_LEN_M + 2:  # room for a blocker on the approach edge
                    sites.append({"kind": "stop", "stop_id": s["id"], "lane": prev.getID(),
                                  "pos": round(prev.getLength() - BLOCKER_LEN_M - 1, 2)})
        for eid in route:
            e = net.getEdge(eid)
            if eid not in stop_edges and e.getLane(0).getLength() >= MIN_SITE_EDGE_M:
                sites.append({"kind": "lane", "edge": eid, "lane": f"{eid}_0", "pos": round(e.getLane(0).getLength() / 2 - BLOCKER_LEN_M / 2, 2),
                              "after_stop": max((s["id"] for s in stops if pos_in_route[s["edge"]] <= pos_in_route[eid]),
                                                key=lambda x: [st["id"] for st in stops].index(x), default=stops[0]["id"])})
        if not sites:
            continue
        counts = Counter()
        gaps = []
        stop_sites = {x["stop_id"]: x for x in sites if x["kind"] == "stop"}
        lane_sites = [x for x in sites if x["kind"] == "lane"]
        for r in post_v:
            if r["violation_type"] == "MOBILE BUS STOP" and r["stop_id"] in stop_sites:
                site = stop_sites[r["stop_id"]]
            else:
                cands = [x for x in lane_sites if x["after_stop"] == r["stop_id"]] or lane_sites or list(stop_sites.values())
                site = cands[len(cands) // 2]
            counts[id(site)] += 1
            if r["last_occurrence"]:
                gaps.append((datetime.fromisoformat(r["last_occurrence"][:19]) - datetime.fromisoformat(r["first_occurrence"][:19])).total_seconds())
        for x in sites:
            x["weight"] = max(float(counts[id(x)]), FLOOR_WEIGHT)
        gaps.sort()
        classes = []
        if len(gaps) >= 5:
            for k in range(5):
                part = gaps[k * len(gaps) // 5:(k + 1) * len(gaps) // 5]
                classes.append({"duration_s": round(min(part[len(part) // 2] + 300.0, 5400.0), 1), "share": 0.2})
        else:
            classes = [{"duration_s": 1012.0, "share": 1.0}]  # midtown 5 Av median class, when too few sightings
        classes[-1]["share"] = round(1 - sum(c["share"] for c in classes[:-1]), 6)
        # cross routes
        cross_routes = []
        rset = set(route)
        for eid in route:
            node = net.getEdge(eid).getToNode()
            if node.getType() != "traffic_light":
                continue
            for inc in node.getIncoming():
                if inc.getID() in rset or not inc.allows("passenger"):
                    continue
                for o, conns in inc.getOutgoing().items():
                    if o.getID() not in rset and o.allows("passenger") and any(c.getDirection() == "s" for c in conns):
                        cross_routes.append([inc.getID(), o.getID()])
                        break
        spec = {
            "net_file": "corridor.net.xml",
            "bus_route_edges": route,
            "bus_stops": [{k: s[k] for k in ("id", "lane", "start_pos", "end_pos")} for s in stops],
            "bus_services": [{k: s[k] for k in ("id", "stop_ids", "share")} for s in stage["services"]],
            "blockage_sites": [{"lane": x["lane"], "pos": x["pos"], "weight": x["weight"]} for x in sites],
            "blockage_durations": classes,
            "cross_routes": cross_routes,
            "additional_files": ["tls_offsets.add.xml"] if (out / "tls_offsets.add.xml").exists() else [],
            "bus_headway_s": 300.0, "begin_s": 0.0, "end_s": 3600.0, "drain_s": 1800.0,
        }
        if not stage["car_ok"]:
            spec["background_route_edges"] = []  # no car path: background disabled below
        (out / "spec.json").write_text(json.dumps(spec, indent=1) + "\n")

        cid = sid
        row = dict(trow)
        row.update(corridor_id=cid, corridor_name=f"{seg['route']} {seg['direction']}: {seg['from_name']} to {seg['to_name']}",
                   route_ids=seg["route"], sumo_config=f"data/sumo/full/{sid}/spec.json")
        corridor_rows.append(list(row.values()))
        header = list(row)
        agg = defaultdict(lambda: [0.0, 0.0, 0.0])
        for r in seg_rows:
            if r["route_id"] != seg["route"] or (r["timepoint_stop_id"], r["next_timepoint_stop_id"]) not in pairs:
                continue
            p = period_of(r["day_of_week"], int(r["hour_of_day"]))
            m = f"{int(r['year']):04d}-{int(r['month']):02d}"
            if p is None or m not in months:
                continue
            n = float(r["bus_trip_count"] or 0)
            if n <= 0:
                continue
            a = agg[(m, p)]
            a[0] += float(r["road_distance"]) * n
            a[1] += float(r["average_travel_time"]) / 60 * n
            a[2] += n
        # drop month-periods with partial coverage (e.g. a timepoint change mid-month):
        # bus-hours below 25% of the segment's median for that period
        for per in PERIOD_HOURS:
            hrs = sorted(v[1] for (m, p_), v in agg.items() if p_ == per)
            if hrs:
                med = hrs[len(hrs) // 2]
                for k in [k for k, v in agg.items() if k[1] == per and v[1] < 0.25 * med]:
                    dropped.append((cid, *k))
                    del agg[k]
        per_trip = {k: rides.get(k, 0) / v[2] for k, v in agg.items() if v[2] > 0 and rides.get(k)}
        mean_pt = {p: (sum(v for (m, q), v in per_trip.items() if q == p) / max(1, sum(1 for (m, q) in per_trip if q == p)))
                   for p in PERIOD_HOURS}
        for (m, p), (mi, hr, n) in sorted(agg.items()):
            speed_rows.append([cid, seg["route"], m, p, f"{mi / hr:.4f}", seg_src[m[:4]], f"{hr:.3f}"])
            hours = month_period_hours(m)
            input_rows.append([cid, m, p, HEADWAY_INPUT, f"{hours[p] * 3600 / n:.1f}", seg_src[m[:4]] + f"; {n:.0f} trips"])
            input_rows.append([cid, m, p, BACKGROUND_INPUT, f"{bg[p] if stage['car_ok'] else 0:.1f}", bg_src])
            input_rows.append([cid, m, p, CROSS_STREET_INPUT, f"{cross[p]:.1f}", cross_src])
            if (m, p) in per_trip:
                input_rows.append([cid, m, p, DWELL_INDEX_INPUT, f"{per_trip[(m, p)] / mean_pt[p]:.4f}",
                                   f"data.ny.gov kv7t-n8in and gxb3-akrn downloaded {stamp['kv7t-n8in+gxb3-akrn']}; {seg['route']} boardings per segment trip relative to the window mean"])
            if m in POST:
                cnt = sum(1 for r in vs if r["first_occurrence"][:7] == m
                          and period_of(["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][
                              date.fromisoformat(r["first_occurrence"][:10]).weekday()], int(r["first_occurrence"][11:13])) == p)
                input_rows.append([cid, m, p, OBSTRUCTION_INPUT, f"{cnt / hours[p]:.4f}",
                                   f"data.ny.gov kh8p-hcbm downloaded {stamp['kh8p-hcbm']}; {seg['route']} violations at the segment's stops; {hours[p]} weekday {p} hours"])
    DATA_OUT.mkdir(parents=True, exist_ok=True)
    write_csv(DATA_OUT / "corridors.csv", header, corridor_rows)
    write_csv(DATA_OUT / "bus_speeds.csv", ["corridor_id", "route_id", "month", "time_period", "avg_speed_mph", "source", "bus_hours"], speed_rows)
    write_csv(DATA_OUT / "scenario_inputs.csv", ["corridor_id", "month", "time_period", "input_name", "value", "source"], input_rows)
    (DATA_OUT / "dropped_months.json").write_text(json.dumps(dropped, indent=1) + "\n")
    print(f"dropped {len(dropped)} partial-coverage month-periods: {dropped}", file=sys.stderr)
    print(f"wrote {DATA_OUT}: {len(corridor_rows)} segments, {len(speed_rows)} speed rows, {len(input_rows)} input rows", file=sys.stderr)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["segments", "network", "data"])
    args = ap.parse_args(argv)
    if args.step == "segments":
        cfg = derive_segments()
        CONFIG.write_text(json.dumps(cfg, indent=1) + "\n")
        print(f"{len(cfg['segments'])} segments, {len(cfg['excluded'])} excluded -> {CONFIG}", file=sys.stderr)
        for s in cfg["segments"]:
            print(s["id"], s["from_name"], "->", s["to_name"], s["road_distance_mi"], file=sys.stderr)
    elif args.step == "network":
        network(json.loads(CONFIG.read_text()))
    else:
        specs_and_data(json.loads(CONFIG.read_text()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
