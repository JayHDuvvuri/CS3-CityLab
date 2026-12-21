#!/usr/bin/env python3
"""Check a corridor SUMO network against OSM, NYC DOT bus lanes, and MTA stops.

Usage:
    python scripts/sumo/check_network.py <net.xml> <extract.osm> <dot_bus_lanes.json> \
        --street "5th Avenue" --dot-street "5 AVENUE" --lat-min 40.7532 --lat-max 40.7725 \
        [--stop LAT,LON ...] [--json out.json]

Prints and optionally writes:
- total edge and traffic light counts;
- the corridor edges (by street name) between lat-min and lat-max, in travel
  order, with each lane's permissions;
- NYC DOT bus lane coverage of each corridor edge;
- which side of the street the given bus stops are on (relative to travel
  direction), to identify the curbside lane;
- the signals netconvert guessed at the corridor edges' downstream nodes.

Coordinates are converted with an affine fit from network x/y to lat/lon,
estimated on nodes that keep their OSM id. The fit error is reported. This
avoids a pyproj dependency.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from citylab.sumo_env import ensure_sumo_home  # noqa: E402

home = ensure_sumo_home()
if home is None:
    raise SystemExit("SUMO not found (pip install eclipse-sumo)")
sys.path.insert(0, os.path.join(str(home), "tools"))
import sumolib  # noqa: E402

M_PER_DEG_LAT = 111_000.0
M_PER_DEG_LON = 84_200.0  # at about 40.76 N


def _solve3(A, B):
    M = [A[i] + [B[i]] for i in range(3)]
    for i in range(3):
        p = max(range(i, 3), key=lambda r: abs(M[r][i]))
        M[i], M[p] = M[p], M[i]
        for r in range(3):
            if r != i:
                f = M[r][i] / M[i][i]
                M[r] = [a - f * b for a, b in zip(M[r], M[i])]
    return [M[i][3] / M[i][i] for i in range(3)]


class Geo:
    """Affine x/y -> lat/lon fitted on shared OSM nodes."""

    def __init__(self, net, osm_nodes):
        pts = [(n.getCoord(), osm_nodes[n.getID()]) for n in net.getNodes() if n.getID() in osm_nodes]
        if len(pts) < 10:
            raise SystemExit("too few OSM nodes in the network to fit coordinates")
        X = [(c[0], c[1], 1.0) for c, _ in pts]
        A = [[sum(r[i] * r[j] for r in X) for j in range(3)] for i in range(3)]
        self.lat = _solve3(A, [sum(r[i] * v[0] for r, (_, v) in zip(X, pts)) for i in range(3)])
        self.lon = _solve3(A, [sum(r[i] * v[1] for r, (_, v) in zip(X, pts)) for i in range(3)])
        err = [((self(c)[0] - v[0]) * M_PER_DEG_LAT) ** 2 + ((self(c)[1] - v[1]) * M_PER_DEG_LON) ** 2 for c, v in pts]
        self.n = len(pts)
        self.rms_m = statistics.mean(err) ** 0.5
        self.max_m = max(err) ** 0.5

    def __call__(self, xy):
        x, y = xy[0], xy[1]
        return (self.lat[0] * x + self.lat[1] * y + self.lat[2], self.lon[0] * x + self.lon[1] * y + self.lon[2])


def _flatten(c, out):
    if c and isinstance(c[0], (int, float)):
        out.append(c)
    else:
        for x in c:
            _flatten(x, out)
    return out


def lane_class(lane) -> str:
    allowed = set(lane._allowed)
    if "passenger" in allowed:
        return "general"
    if "bus" in allowed:
        return "bus"
    return "other"


def side_of(edge, geo, lat, lon) -> tuple[str, float]:
    """'right' or 'left' of the edge's travel direction, and distance in metres."""
    shape = edge.getShape()
    best = None
    for (x1, y1), (x2, y2) in zip(shape, shape[1:]):
        a, b = geo((x1, y1)), geo((x2, y2))
        ax, ay = a[1] * M_PER_DEG_LON, a[0] * M_PER_DEG_LAT
        bx, by = b[1] * M_PER_DEG_LON, b[0] * M_PER_DEG_LAT
        px, py = lon * M_PER_DEG_LON, lat * M_PER_DEG_LAT
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy or 1e-9
        t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
        cx, cy = ax + t * dx, ay + t * dy
        dist = ((px - cx) ** 2 + (py - cy) ** 2) ** 0.5
        cross = dx * (py - ay) - dy * (px - ax)
        if best is None or dist < best[1]:
            best = ("left" if cross > 0 else "right", dist)
    return best


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("net")
    ap.add_argument("osm")
    ap.add_argument("dot")
    ap.add_argument("--street", required=True)
    ap.add_argument("--dot-street", required=True)
    ap.add_argument("--lat-min", type=float, required=True)
    ap.add_argument("--lat-max", type=float, required=True)
    ap.add_argument("--stop", action="append", default=[], help="LAT,LON of a bus stop on the corridor")
    ap.add_argument("--json", type=Path)
    args = ap.parse_args(argv)

    net = sumolib.net.readNet(args.net)
    osm_nodes = {n.get("id"): (float(n.get("lat")), float(n.get("lon"))) for n in ET.parse(args.osm).getroot().iter("node")}
    geo = Geo(net, osm_nodes)
    edges = [e for e in net.getEdges() if e.getFunction() != "internal"]
    report = {
        "net": args.net,
        "edge_count": len(edges),
        "traffic_light_count": len(net.getTrafficLights()),
        "coordinate_fit": {"nodes": geo.n, "rms_m": round(geo.rms_m, 2), "max_m": round(geo.max_m, 2)},
    }

    dot_rows = [r for r in json.loads(Path(args.dot).read_text()) if r.get("street") == args.dot_street]
    dot_spans = []
    for r in dot_rows:
        pts = _flatten(r["the_geom"]["coordinates"], [])
        lats = [p[1] for p in pts]
        dot_spans.append((min(lats), max(lats), r.get("lane_type1"), r.get("hours"), r.get("days")))

    corridor = []
    for e in edges:
        if e.getName() != args.street:
            continue
        la1, la2 = geo(e.getFromNode().getCoord())[0], geo(e.getToNode().getCoord())[0]
        lo, hi = min(la1, la2), max(la1, la2)
        if hi < args.lat_min or lo > args.lat_max:
            continue
        span = hi - lo or 1e-9
        cover = {}
        for a, b, kind, hours, days in dot_spans:
            ov = max(0.0, min(hi, b) - max(lo, a))
            if ov > 0:
                key = f"{kind} ({hours}, {days})"
                cover[key] = cover.get(key, 0.0) + ov / span
        corridor.append({
            "edge": e.getID(),
            "from_lat": round(la1, 5),
            "to_lat": round(la2, 5),
            "length_m": round(e.getLength(), 1),
            "lanes": [lane_class(l) for l in e.getLanes()],
            "dot_cover": {k: round(min(v, 1.0), 2) for k, v in cover.items()},
            "to_node_type": e.getToNode().getType(),
            "to_node_tls": e.getToNode().getType() == "traffic_light",
        })
    corridor.sort(key=lambda d: -d["from_lat"])
    report["corridor_edges"] = corridor
    report["corridor_length_m"] = round(sum(d["length_m"] for d in corridor), 1)
    report["corridor_signals"] = [d["edge"] for d in corridor if d["to_node_tls"]]

    stops = []
    for s in args.stop:
        lat, lon = map(float, s.split(","))
        near = [net.getEdge(d["edge"]) for d in corridor]
        best = min(((side_of(e, geo, lat, lon), e.getID()) for e in near), key=lambda t: t[0][1])
        stops.append({"stop": s, "edge": best[1], "side": best[0][0], "distance_m": round(best[0][1], 1)})
    report["stops"] = stops

    print(json.dumps(report, indent=1))
    if args.json:
        args.json.write_text(json.dumps(report, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
