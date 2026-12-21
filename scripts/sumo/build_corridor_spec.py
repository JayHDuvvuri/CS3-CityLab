#!/usr/bin/env python3
"""Write a SumoCorridorSpec JSON for a test segment of a built network.

Usage:
    python scripts/sumo/build_corridor_spec.py <net.xml> <extract.osm> <check.json> <out_spec.json>
        --gtfs DIR --routes M2,M4 --first-stop 400124 --last-stop 400135
        --violations data/raw/violations_kh8p-hcbm.csv
        [--violations-from 2025-08-01 --violations-to 2026-05-01]
        [--exclude-status "TECHNICAL ISSUE/OTHER"] [--headway-s 300] [--end-s 3600] [--drain-s 1800]

Stops and services (MTA GTFS):
- Stops: every GTFS stop of the given routes between ``first-stop`` and the
  end of the corridor, in travel order, projected onto lane 0 (the curb
  lane, see check_network.py). Each stop spans 20 m ending at the projected
  position, clipped to the lane.
- Services: the distinct stopping patterns on the segment among weekday trips
  that reach the first stop between 07:00 and 19:00. ``share`` is each
  pattern's fraction of those trips.

Blockage sites (lane 0), weighted by ACE violations in the given window:
- one just upstream of each stop, weighted by MOBILE BUS STOP violations whose
  stop_id is that stop (or the nearest stop by latitude);
- one mid-block on every route edge of at least 40 m without a stop, weighted
  by MOBILE BUS LANE and MOBILE DOUBLE PARKED violations located on that
  edge (or the nearest such edge by latitude). Sites with no violations get
  a small floor weight (0.5) so every site can be used.

Route: the bus-permitted shortest path between the first and last stop edges
through the corridor edges in check.json. General traffic uses the same path.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from check_network import Geo, sumolib  # noqa: E402

STOP_LEN_M = 20.0
BLOCKER_LEN_M = 6.5
MIN_SITE_EDGE_M = 40.0
FLOOR_WEIGHT = 0.5
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday")


def to_xy(geo: Geo, lat: float, lon: float) -> tuple[float, float]:
    a, b, c = geo.lat
    d, e, f = geo.lon
    det = a * e - b * d
    return ((lat - c) * e - b * (lon - f)) / det, (a * (lon - f) - d * (lat - c)) / det


def load_gtfs(gtfs: Path, routes: set[str], first_stop: str, corridor_stop_ids: set[str] | None = None):
    stops = {r["stop_id"]: r for r in csv.DictReader((gtfs / "stops.txt").open())}
    weekday_services = {
        r["service_id"] for r in csv.DictReader((gtfs / "calendar.txt").open()) if all(r[d] == "1" for d in WEEKDAYS)
    }
    trips = {
        r["trip_id"]: r for r in csv.DictReader((gtfs / "trips.txt").open())
        if r["route_id"] in routes and r["service_id"] in weekday_services
    }
    seqs: dict[str, list[tuple[int, str, str]]] = {}
    for r in csv.DictReader((gtfs / "stop_times.txt").open()):
        if r["trip_id"] in trips:
            seqs.setdefault(r["trip_id"], []).append((int(r["stop_sequence"]), r["stop_id"], r["arrival_time"]))
    return stops, trips, seqs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("net", type=Path)
    ap.add_argument("osm", type=Path)
    ap.add_argument("check_json", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--gtfs", type=Path, required=True)
    ap.add_argument("--routes", default="M2,M4")
    ap.add_argument("--first-stop", required=True)
    ap.add_argument("--last-stop", required=True, help="last stop that ends the segment (inclusive)")
    ap.add_argument("--violations", type=Path, required=True)
    ap.add_argument("--violations-from", default="2025-08-01")
    ap.add_argument("--violations-to", default="2026-05-01")
    ap.add_argument("--exclude-status", action="append", default=["TECHNICAL ISSUE/OTHER"])
    ap.add_argument("--headway-s", type=float, default=300.0)
    ap.add_argument("--end-s", type=float, default=3600.0)
    ap.add_argument("--drain-s", type=float, default=1800.0)
    args = ap.parse_args(argv)

    net = sumolib.net.readNet(str(args.net))
    osm_nodes = {n.get("id"): (float(n.get("lat")), float(n.get("lon"))) for n in ET.parse(args.osm).getroot().iter("node")}
    geo = Geo(net, osm_nodes)
    check = json.loads(args.check_json.read_text())
    corridor_ids = [d["edge"] for d in check["corridor_edges"]]
    edge_lat = {d["edge"]: (min(d["from_lat"], d["to_lat"]), max(d["from_lat"], d["to_lat"])) for d in check["corridor_edges"]}
    corridor = [net.getEdge(i) for i in corridor_ids]

    # --- GTFS stops and patterns on the segment
    gstops, trips, seqs = load_gtfs(args.gtfs, set(args.routes.split(",")), args.first_stop)
    last_lat = float(gstops[args.last_stop]["stop_lat"])
    first_lat = float(gstops[args.first_stop]["stop_lat"])
    patterns: Counter = Counter()
    for tid, seq in seqs.items():
        seq.sort()
        ids = [s for _, s, _ in seq]
        if args.first_stop not in ids:
            continue
        i0 = ids.index(args.first_stop)
        hh = int(seq[i0][2].split(":")[0])
        if not 7 <= hh < 19:
            continue
        seg = []
        for _, sid, _ in seq[i0:]:
            lat = float(gstops[sid]["stop_lat"])
            if lat < last_lat - 1e-6 or lat > first_lat + 1e-6:
                break
            seg.append(sid)
        patterns[(trips[tid]["route_id"], tuple(seg))] += 1
    n_trips = sum(patterns.values())
    stop_ids_ordered = sorted({s for (_, seg) in patterns for s in seg}, key=lambda s: -float(gstops[s]["stop_lat"]))

    stops = []
    for sid in stop_ids_ordered:
        lat, lon = float(gstops[sid]["stop_lat"]), float(gstops[sid]["stop_lon"])
        x, y = to_xy(geo, lat, lon)
        best = None
        for e in corridor:
            pos, dist = sumolib.geomhelper.polygonOffsetAndDistanceToPoint((x, y), e.getLane(0).getShape())
            if best is None or dist < best[2]:
                best = (e, pos, dist)
        e, pos, dist = best
        length = e.getLane(0).getLength()
        end = max(min(pos, length), min(STOP_LEN_M, length))
        stops.append({"id": sid, "name": gstops[sid]["stop_name"], "lat": lat, "edge": e.getID(),
                      "lane": f"{e.getID()}_0", "start_pos": round(max(0.0, end - STOP_LEN_M), 2),
                      "end_pos": round(end, 2), "snap_distance_m": round(dist, 1)})

    route, _ = net.getShortestPath(net.getEdge(stops[0]["edge"]), net.getEdge(stops[-1]["edge"]), vClass="bus")
    if not route:
        raise SystemExit("no bus path between the first and last stop edges")
    route_ids = [e.getID() for e in route]
    off = [i for i in route_ids if i not in corridor_ids]
    if off:
        raise SystemExit(f"bus path leaves the corridor: {off}")
    # stops must be in route order along the path
    pos_in_route = {eid: i for i, eid in enumerate(route_ids)}
    stops.sort(key=lambda s: (pos_in_route[s["edge"]], s["end_pos"]))

    services = []
    for (rid, seg), n in sorted(patterns.items(), key=lambda kv: -kv[1]):
        label = f"{rid}_{len(seg)}stops"
        services.append({"id": label, "route_id": rid, "stop_ids": list(seg), "share": n / n_trips, "trips": n})
    total_share = sum(s["share"] for s in services)
    for s in services:
        s["share"] = round(s["share"] / total_share, 6)
    services[-1]["share"] = round(1.0 - sum(s["share"] for s in services[:-1]), 6)

    # --- blockage sites
    stop_edges = {s["edge"] for s in stops}
    sites = []
    for s in stops:
        lane_len = net.getEdge(s["edge"]).getLane(0).getLength()
        if s["start_pos"] >= BLOCKER_LEN_M + 1:
            sites.append({"kind": "stop", "stop_id": s["id"], "lane": s["lane"],
                          "pos": round(s["start_pos"] - BLOCKER_LEN_M - 1, 2), "lat": s["lat"]})
        else:
            i = pos_in_route[s["edge"]]
            if i == 0:
                continue  # first stop at the start of the route: no room upstream
            prev = net.getEdge(route_ids[i - 1]).getLane(0)
            sites.append({"kind": "stop", "stop_id": s["id"], "lane": prev.getID(),
                          "pos": round(max(0.0, prev.getLength() - BLOCKER_LEN_M - 1), 2), "lat": s["lat"]})
    for e in route:
        if e.getID() in stop_edges or e.getLane(0).getLength() < MIN_SITE_EDGE_M:
            continue
        lo, hi = edge_lat[e.getID()]
        sites.append({"kind": "lane", "edge": e.getID(), "lane": f"{e.getID()}_0",
                      "pos": round(e.getLane(0).getLength() / 2 - BLOCKER_LEN_M / 2, 2), "lat": (lo + hi) / 2})

    stop_sites = [x for x in sites if x["kind"] == "stop"]
    lane_sites = [x for x in sites if x["kind"] == "lane"]
    counts: Counter = Counter()
    n_used = Counter()
    for r in csv.DictReader(args.violations.open(newline="", encoding="utf-8")):
        if r["violation_status"] in args.exclude_status:
            continue
        if not (args.violations_from <= r["first_occurrence"][:10] < args.violations_to):
            continue
        if not (r["stop_name"] or "").startswith("5 AV/") or not r["bus_stop_latitude"]:
            continue
        slat = float(r["bus_stop_latitude"])
        if not (last_lat - 1e-6 < slat <= first_lat + 1e-6):
            continue
        if r["violation_type"] == "MOBILE BUS STOP":
            match = [x for x in stop_sites if x["stop_id"] == r["stop_id"]]
            site = match[0] if match else min(stop_sites, key=lambda x: abs(x["lat"] - slat))
        else:
            vlat = float(r["violation_latitude"] or slat)
            site = min(lane_sites, key=lambda x: abs(x["lat"] - vlat))
        counts[id(site)] += 1
        n_used[r["violation_type"]] += 1
    for x in sites:
        x["violations"] = counts[id(x)]
        x["weight"] = max(float(counts[id(x)]), FLOOR_WEIGHT)

    rel = os.path.relpath(args.net.resolve(), args.out.resolve().parent)
    spec = {
        "net_file": rel,
        "bus_route_edges": route_ids,
        "bus_stops": [{k: s[k] for k in ("id", "lane", "start_pos", "end_pos")} for s in stops],
        "bus_services": [{k: s[k] for k in ("id", "stop_ids", "share")} for s in services],
        "blockage_sites": [{"lane": x["lane"], "pos": x["pos"], "weight": x["weight"]} for x in sites],
        "bus_headway_s": args.headway_s,
        "begin_s": 0.0,
        "end_s": args.end_s,
        "drain_s": args.drain_s,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(spec, indent=1) + "\n")
    info = {
        "route_edges": len(route_ids),
        "route_edge_length_m": round(sum(e.getLength() for e in route), 1),
        "stops": [{k: s[k] for k in ("id", "name", "edge", "start_pos", "end_pos", "snap_distance_m")} for s in stops],
        "services": [{k: s[k] for k in ("id", "route_id", "trips", "share", "stop_ids")} for s in services],
        "blockage_sites": [{k: x.get(k) for k in ("kind", "stop_id", "edge", "lane", "pos", "violations", "weight")} for x in sites],
        "violations_used": dict(n_used),
        "violation_window": [args.violations_from, args.violations_to],
    }
    info_path = args.out.with_name(args.out.stem + "_info.json")
    info_path.write_text(json.dumps(info, indent=1) + "\n")
    print(json.dumps({k: info[k] for k in ("route_edges", "route_edge_length_m", "violations_used")}, indent=1))
    for s in info["services"]:
        print(s["id"], s["trips"], s["share"], len(s["stop_ids"]))
    for s in info["stops"]:
        print(s)
    print(f"{len(sites)} blockage sites ({len(stop_sites)} stop, {len(lane_sites)} mid-block)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
