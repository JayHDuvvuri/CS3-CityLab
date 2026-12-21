#!/usr/bin/env python3
"""Build SUMO networks and corridor specs for every segment in a config.

Usage:
    .venv/bin/python scripts/sumo/build_segments.py [--config config/segments_m2_m4.json] [--only CORRIDOR_ID]

Steps (see docs/sumo_network_build.md):
1. OSM extract for the config's bounding box (Overpass), if missing, and the
   NYC DOT bus lane layer for the segments' streets.
2. One base network for the extract (scripts/sumo/build_network.sh) with a
   90 s signal cycle.
3. Per segment, in data/sumo/<corridor_id>/: network check, NYC DOT bus-lane
   patch, network rebuilt from the base plain files with the patch (so lane
   connections respect the new permissions), connectivity check, second check, corridor spec (GTFS stops and
   services, weighted blockage sites, blockage duration classes, cross-street
   routes), and coordinated signal offsets for the bus direction.

Needs scripts/fetch_ace_data.py to have run (violations and GTFS).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from citylab.sumo_env import ensure_sumo_home, find_binary  # noqa: E402

PY = sys.executable
RAW = ROOT / "data/raw"
SUMO_DIR = ROOT / "data/sumo"
HIGHWAYS = "^(motorway|trunk|primary|secondary|tertiary|unclassified|residential)(_link)?$"


def run(cmd: list[str], **kw) -> None:
    print("+", " ".join(str(c) for c in cmd), file=sys.stderr)
    subprocess.run([str(c) for c in cmd], check=True, cwd=ROOT, **kw)


def fetch_osm(bbox: list[float], out: Path) -> None:
    if out.exists() and out.stat().st_size > 0:
        return
    q = f'[out:xml][timeout:180];(way["highway"~"{HIGHWAYS}"]({bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]}););(._;>;);out meta;'
    out.parent.mkdir(parents=True, exist_ok=True)
    (out.parent / "query.overpassql").write_text(q + "\n")
    data = urllib.parse.urlencode({"data": q}).encode()
    for attempt in range(5):
        try:
            req = urllib.request.Request("https://overpass-api.de/api/interpreter", data=data,
                                         headers={"User-Agent": "citylab-osm-extract/0.1"})
            with urllib.request.urlopen(req, timeout=300) as resp:
                out.write_bytes(resp.read())
            (out.parent / "downloaded_at.txt").write_text(datetime.now(timezone.utc).isoformat(timespec="seconds") + "\n")
            return
        except Exception as exc:  # noqa: BLE001
            print(f"overpass attempt {attempt + 1} failed: {exc}", file=sys.stderr)
            import time
            time.sleep(20)
    raise SystemExit("could not download the OSM extract")


def fetch_dot_bus_lanes(streets: list[str], out: Path) -> None:
    if out.exists() and out.stat().st_size > 0:
        return
    where = " OR ".join(f"upper(street)='{s}'" for s in streets)
    url = "https://data.cityofnewyork.us/resource/ycrg-ses3.json?" + urllib.parse.urlencode({"$where": where, "$limit": 5000})
    with urllib.request.urlopen(url, timeout=120) as resp:
        out.write_bytes(resp.read())
    (out.parent / "downloaded_at.txt").write_text(datetime.now(timezone.utc).isoformat(timespec="seconds") + "\n")


def check_connectivity(net_path: Path, route: list[str]) -> None:
    """Every consecutive route edge pair needs a bus-to-bus and a car-to-car lane connection."""
    sys.path.insert(0, os.path.join(os.environ["SUMO_HOME"], "tools"))
    import sumolib

    net = sumolib.net.readNet(str(net_path))
    bad = []
    for a, b in zip(route, route[1:]):
        conns = net.getEdge(a).getOutgoing().get(net.getEdge(b), [])
        for vc in ("bus", "passenger"):
            if not any(c.getFromLane().allows(vc) and c.getToLane().allows(vc) for c in conns):
                bad.append((a, b, vc))
    if bad:
        raise SystemExit(f"{net_path}: missing lane connections along the route: {bad}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", type=Path, default=ROOT / "config/segments_m2_m4.json")
    ap.add_argument("--only", default=None)
    args = ap.parse_args(argv)
    home = ensure_sumo_home()
    if home is None or find_binary("netconvert") is None:
        raise SystemExit("SUMO not found (pip install eclipse-sumo)")
    os.environ["PATH"] = str(Path(find_binary("netconvert")).parent) + os.pathsep + os.environ["PATH"]
    cfg = json.loads(args.config.read_text())

    osm = RAW / "osm/m2_m4.osm"
    dot = RAW / "nycdot/bus_lanes_ycrg-ses3.json"
    fetch_osm(cfg["osm_bbox"], osm)
    fetch_dot_bus_lanes(sorted({s["dot_street"] for s in cfg["segments"]}), dot)

    base_dir = SUMO_DIR / "base"
    # 90 s cycle: typical Manhattan avenue cycle (assumption; NYC DOT timings are not published)
    run(["scripts/sumo/build_network.sh", osm, base_dir, "base", "--tls.cycle.time", "90"])
    base = base_dir / "base.net.xml"
    # Plain files of the base network. Each segment's network is rebuilt from
    # them with its bus-lane patch, so netconvert recomputes lane connections
    # with the new permissions (patching a finished .net.xml keeps the old
    # connections, which can leave general traffic with no connection).
    run([find_binary("netconvert"), "-s", base, "--plain-output-prefix", base_dir / "plain", "--no-warnings"])

    for seg in cfg["segments"]:
        cid = seg["corridor_id"]
        if args.only and cid != args.only:
            continue
        out = SUMO_DIR / cid
        out.mkdir(parents=True, exist_ok=True)
        lo, hi = sorted((seg["first_stop_lat"], seg["last_stop_lat"]))
        check = ["--street", seg["osm_street"], "--dot-street", seg["dot_street"], "--lat-min", f"{lo - 0.0002:.6f}",
                 "--lat-max", f"{hi + 0.0002:.6f}"]
        for st in seg["check_stops"]:
            check += ["--stop", st]
        run([PY, "scripts/sumo/check_network.py", base, osm, dot, *check, "--json", out / "check_base.json"],
            stdout=subprocess.DEVNULL)
        run([PY, "scripts/sumo/patch_bus_lanes.py", out / "check_base.json", dot, out / "bus_lanes.edg.xml",
             "--dot-street", seg["dot_street"], "--shared-lane-access", "bus"])
        net = out / "corridor.net.xml"
        run([find_binary("netconvert"), "--node-files", base_dir / "plain.nod.xml",
             "--edge-files", f"{base_dir / 'plain.edg.xml'},{out / 'bus_lanes.edg.xml'}",
             "--type-files", base_dir / "plain.typ.xml", "--tls.cycle.time", "90",
             "--output.street-names", "true", "--no-turnarounds", "true", "--no-warnings", "-o", net])
        run([PY, "scripts/sumo/check_network.py", net, osm, dot, *check, "--json", out / "check_patched.json"],
            stdout=subprocess.DEVNULL)
        run([PY, "scripts/sumo/build_corridor_spec.py", net, osm, out / "check_patched.json", out / "spec.json",
             "--gtfs", RAW / "gtfs/manhattan", "--routes", "M2,M4", "--first-stop", seg["gtfs_first_stop"],
             "--last-stop", seg["gtfs_last_stop"], "--violations", RAW / "violations_kh8p-hcbm.csv",
             "--violation-stop-prefix", seg["violation_stop_prefix"],
             "--violations-from", "2025-08-01", "--violations-to", "2026-01-01",
             "--additional-file", out / "tls_offsets.add.xml"])
        spec = json.loads((out / "spec.json").read_text())
        check_connectivity(net, spec["bus_route_edges"])
        (out / "progression.rou.xml").write_text(
            '<routes><vType id="car" vClass="passenger"/>'
            f'<route id="avenue" edges="{" ".join(spec["bus_route_edges"])}"/>'
            '<vehicle id="v0" type="car" route="avenue" depart="0"/></routes>\n')
        run([PY, Path(home) / "tools/tlsCoordinator.py", "-n", net, "-r", out / "progression.rou.xml",
             "-o", out / "tls_offsets.add.xml"], stdout=subprocess.DEVNULL)
        print(f"built {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
