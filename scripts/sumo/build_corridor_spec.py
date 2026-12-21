#!/usr/bin/env python3
"""Write a SumoCorridorSpec JSON for a test segment of a built network.

Usage:
    python scripts/sumo/build_corridor_spec.py <net.xml> <extract.osm> <check.json> <out_spec.json>
        --stop ID,LAT,LON --stop ID,LAT,LON [--headway-s 300] [--end-s 3600] [--drain-s 1800]
        [--min-site-edge-m 40]

- Route: the bus-permitted shortest path from the edge nearest the first stop
  to the edge nearest the last stop, through the corridor edges in check.json.
- Stops: each stop point is projected onto lane 0 (the curb lane, see
  check_network.py) of its nearest corridor edge; the stop spans 20 m ending
  at the projected position, clipped to the lane.
- Blockage sites: lane 0, at the middle of every route edge at least
  ``--min-site-edge-m`` long that does not contain a stop. The obstruction
  rate is split evenly across sites (TODO in sumo_inputs.write_additional:
  weight by observed violation locations).
- Headway is a fallback; the scenario input bus_headway_s overrides it.
- Paths in the JSON are relative to the JSON file.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from check_network import M_PER_DEG_LAT, M_PER_DEG_LON, Geo, sumolib  # noqa: E402

STOP_LEN_M = 20.0


def to_xy(geo: Geo, lat: float, lon: float) -> tuple[float, float]:
    a, b, c = geo.lat
    d, e, f = geo.lon
    det = a * e - b * d
    return ((lat - c) * e - b * (lon - f)) / det, (a * (lon - f) - d * (lat - c)) / det


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("net", type=Path)
    ap.add_argument("osm", type=Path)
    ap.add_argument("check_json", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--stop", action="append", required=True, help="ID,LAT,LON in travel order")
    ap.add_argument("--headway-s", type=float, default=300.0)
    ap.add_argument("--end-s", type=float, default=3600.0)
    ap.add_argument("--drain-s", type=float, default=1800.0)
    ap.add_argument("--min-site-edge-m", type=float, default=40.0)
    args = ap.parse_args(argv)

    net = sumolib.net.readNet(str(args.net))
    osm_nodes = {n.get("id"): (float(n.get("lat")), float(n.get("lon"))) for n in ET.parse(args.osm).getroot().iter("node")}
    geo = Geo(net, osm_nodes)
    corridor_ids = [d["edge"] for d in json.loads(args.check_json.read_text())["corridor_edges"]]
    corridor = [net.getEdge(i) for i in corridor_ids]

    stops = []
    for spec in args.stop:
        sid, lat, lon = spec.split(",")
        x, y = to_xy(geo, float(lat), float(lon))
        best = None
        for e in corridor:
            lane = e.getLane(0)
            pos, dist = sumolib.geomhelper.polygonOffsetAndDistanceToPoint((x, y), lane.getShape())
            if best is None or dist < best[2]:
                best = (e, pos, dist)
        e, pos, dist = best
        length = e.getLane(0).getLength()
        end = max(min(pos, length), min(STOP_LEN_M, length))
        start = max(0.0, end - STOP_LEN_M)
        stops.append({"id": sid, "edge": e.getID(), "lane": f"{e.getID()}_0", "start_pos": round(start, 2),
                      "end_pos": round(end, 2), "snap_distance_m": round(dist, 1)})

    route, _cost = net.getShortestPath(net.getEdge(stops[0]["edge"]), net.getEdge(stops[-1]["edge"]), vClass="bus")
    if not route:
        raise SystemExit("no bus path between the first and last stop edges")
    off_corridor = [e.getID() for e in route if e.getID() not in corridor_ids]
    if off_corridor:
        raise SystemExit(f"bus path leaves the corridor: {off_corridor}")
    stop_edges = {s["edge"] for s in stops}
    sites = [
        {"lane": f"{e.getID()}_0", "pos": round(e.getLane(0).getLength() / 2 - 3.25, 2)}
        for e in route
        if e.getID() not in stop_edges and e.getLane(0).getLength() >= args.min_site_edge_m
    ]

    rel = os.path.relpath(args.net.resolve(), args.out.resolve().parent)
    spec = {
        "net_file": rel,
        "bus_route_edges": [e.getID() for e in route],
        "bus_stops": [{k: s[k] for k in ("id", "lane", "start_pos", "end_pos")} for s in stops],
        "blockage_sites": sites,
        "bus_headway_s": args.headway_s,
        "begin_s": 0.0,
        "end_s": args.end_s,
        "drain_s": args.drain_s,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(spec, indent=1) + "\n")
    route_len = sum(e.getLength() for e in route)
    print(json.dumps({"route_edges": len(route), "route_edge_length_m": round(route_len, 1),
                      "stops": stops, "blockage_sites": len(sites)}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
