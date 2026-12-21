#!/usr/bin/env python3
"""Generate the second example proposal: loading on every stop-free block of a
section of a corridor's curb bus lane, with a fix that moves each block's
loading onto the adjoining cross street.

Usage:
    .venv/bin/python scripts/make_block_conversion_proposal.py data/sumo/M2_M4_5AV_SB \\
        --from-edge 1530262945#0 --to-edge 1174928402#0 --out config/proposals/<name>.json

HYPOTHETICAL: written to exercise the stress test, not a real proposal.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from citylab.sumo_env import ensure_sumo_home  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("corridor_dir", type=Path)
    ap.add_argument("--from-edge", required=True)
    ap.add_argument("--to-edge", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--name", default="")
    args = ap.parse_args(argv)
    sys.path.insert(0, os.path.join(str(ensure_sumo_home()), "tools"))
    import sumolib

    spec = json.loads((args.corridor_dir / "spec.json").read_text())
    net = sumolib.net.readNet(str(args.corridor_dir / spec["net_file"]))
    route = spec["bus_route_edges"]
    section = route[route.index(args.from_edge):route.index(args.to_edge) + 1]
    stop_edges = {s["lane"].rsplit("_", 1)[0] for s in spec["bus_stops"]}
    sites, fix_sites, skipped = [], [], []
    for eid in section:
        e = net.getEdge(eid)
        if eid in stop_edges or e.getLength() < 40:
            skipped.append(eid)
            continue
        sites.append({"location": f"{eid}_0", "pos": round(e.getLength() / 2 - 3.25, 2)})
        # cross streets only: Central Park transverse roads are not curbside streets
        cross = [o for o in e.getToNode().getOutgoing() if o.getID() not in route and o.allows("passenger")
                 and o.getLength() >= 40 and "Transverse" not in (o.getName() or "")]
        if cross:
            c = cross[0]
            fix_sites.append({"location": f"{c.getID()}_0", "pos": 20.0, "on": c.getName()})
    name = args.name or f"Curb bus lane converted to loading on {len(sites)} blocks (hypothetical)"
    prop = {
        "note": "HYPOTHETICAL example to exercise the stress test. It is not a real NYC DOT or MTA proposal.",
        "corridor_id": args.corridor_dir.name,
        "data_dir": "data/ace_m2_m4",
        "calibration_results": f"results/ace_rediscovery_{args.corridor_dir.name}.json",
        "base": {"month": "2025-10", "period": "peak"},
        "change": {"name": name,
                   "description": f"Loading allowed in the curb lane mid-block on every block without a bus stop from "
                                  f"edge {args.from_edge} to {args.to_edge} ({len(sites)} blocks; skipped {skipped}).",
                   "sites": [{k: v for k, v in s.items()} for s in sites], "duration_s": 600},
        "fix": {"name": f"The same loading moved to the adjoining cross streets ({len(fix_sites)} sites) (hypothetical)",
                "description": "Each block's loading moved onto the first cross street leaving the corridor at the block's "
                               "downstream end, 20 m from the avenue: " + ", ".join(sorted({s['on'] for s in fix_sites})),
                "sites": [{"location": s["location"], "pos": s["pos"]} for s in fix_sites], "duration_s": 600},
        "levels": [6, 12, 24, 36, 48, 72, 96, 144],
        "traffic_factors": [1.0, 2.0, 3.33],
        "traffic_note": "Traffic factors multiply the calibrated background_scale. 3.33 is about the NYC DOT counted volume for the 5 Av SB calibration (background_scale 0.3).",
        "seeds": list(range(12)),
        "criterion": {"max_mean_speed_drop_pct": 10.0, "max_p90_time_increase_pct": 20.0},
    }
    args.out.write_text(json.dumps(prop, indent=1) + "\n")
    print(f"{len(sites)} change sites, {len(fix_sites)} fix sites, skipped {skipped} -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
