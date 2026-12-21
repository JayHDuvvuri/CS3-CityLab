#!/usr/bin/env python3
"""Combine per-segment rediscovery results into route-level results.

Usage:
    .venv/bin/python scripts/full_routes/aggregate_full_routes.py [--results results/full] [--out results/full_routes_summary.json]

For each route-direction, route, and all segments, and for each period:

    observed speed  = sum(observed miles) / sum(observed hours)
    simulated pre   = sum(miles) / sum(miles / simulated speed)
    predicted post  = sum(miles) / sum(miles / predicted speed)

over the segment-months of the window, where miles are the observed
bus-miles (speed x bus_hours from data/ace_m2_m4_full/bus_speeds.csv). This
is the same distance-over-time aggregation used for single segments, so a
segment counts in proportion to the bus-miles it carries.

MTA route-level weekday speeds (cudb-vcni, whole routes, MTA's own peak
definition) are reported alongside for context; they cover parts of the
routes outside the modeled segments.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

# Analysis windows (docs/decisions.md section 2): five matched months each.
# Segment selection (derive_segments) still uses the 9-month availability rule.
PRE = ["2024-08", "2024-09", "2024-10", "2024-11", "2024-12"]
SELECT_PRE = PRE + ["2025-01", "2025-02", "2025-03", "2025-04"]
POST = ["2025-08", "2025-09", "2025-10", "2025-11", "2025-12"]
SELECT_POST = POST + ["2026-01", "2026-02", "2026-03", "2026-04"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", type=Path, default=Path("results/full"))
    ap.add_argument("--data", type=Path, default=Path("data/ace_m2_m4_full"))
    ap.add_argument("--out", type=Path, default=Path("results/full_routes_summary.json"))
    args = ap.parse_args(argv)

    miles: dict[tuple[str, str, str], float] = defaultdict(float)
    hours: dict[tuple[str, str, str], float] = defaultdict(float)
    for r in csv.DictReader((args.data / "bus_speeds.csv").open()):
        k = (r["corridor_id"], r["month"], r["time_period"])
        h = float(r["bus_hours"])
        miles[k] += float(r["avg_speed_mph"]) * h
        hours[k] += h

    seg_results, missing = {}, []
    for cid in sorted({k[0] for k in miles}):
        path = args.results / f"{cid}.json"
        if not path.exists():
            missing.append(cid)
            continue
        d = json.loads(path.read_text())
        sim = {(x["month"], x["time_period"]): x["speed_mph"] for x in d["calibration"]["simulated_pre"]}
        sim.update({(x["month"], x["time_period"]): x["speed_mph"] for x in d["predicted_post"]})
        seg_results[cid] = {"sim": sim, "comparisons": d["comparisons"], "rmse": d["calibration"]["rmse_mph"],
                            "params": d["calibration"]["params"], "fitted_pre": d["calibration"]["fitted_pre_obstruction"],
                            "near_best": len(d["calibration"]["near_best"])}

    def group_of(cid: str) -> list[str]:
        route, direction = cid.split("_")[:2]
        return [f"{route}_{direction}", route, "ALL"]

    acc = defaultdict(lambda: defaultdict(float))
    for cid, res in seg_results.items():
        for (c, m, p), mi in miles.items():
            if c != cid or (m, p) not in res["sim"]:
                continue
            phase = "pre" if m in PRE else "post" if m in POST else None
            if phase is None:
                continue
            for g in group_of(cid):
                for per in (p, "all"):
                    a = acc[(g, per)]
                    a[f"{phase}_miles"] += mi
                    a[f"{phase}_obs_hours"] += hours[(c, m, p)]
                    a[f"{phase}_model_hours"] += mi / res["sim"][(m, p)]

    rows = []
    for (g, per), a in sorted(acc.items()):
        if not a["pre_miles"] or not a["post_miles"]:
            continue
        o_pre, o_post = a["pre_miles"] / a["pre_obs_hours"], a["post_miles"] / a["post_obs_hours"]
        s_pre, p_post = a["pre_miles"] / a["pre_model_hours"], a["post_miles"] / a["post_model_hours"]
        o_chg, p_chg = o_post - o_pre, p_post - s_pre
        rows.append({"group": g, "time_period": per, "observed_pre_mph": o_pre, "observed_post_mph": o_post,
                     "simulated_pre_mph": s_pre, "predicted_post_mph": p_post,
                     "observed_change_mph": o_chg, "predicted_change_mph": p_chg, "error_mph": p_chg - o_chg,
                     "observed_change_pct": 100 * o_chg / o_pre, "predicted_change_pct": 100 * p_chg / s_pre,
                     "error_pct_points": 100 * p_chg / s_pre - 100 * o_chg / o_pre,
                     "pre_bus_miles": a["pre_miles"], "post_bus_miles": a["post_miles"]})

    # MTA route-level weekday speeds for context
    mta = defaultdict(lambda: defaultdict(list))
    rl = Path("data/ace_m2_m4/route_level_speeds.csv")
    if rl.exists():
        for r in csv.DictReader(rl.open()):
            ph = "pre" if r["month"] in PRE else "post" if r["month"] in POST else None
            if ph:
                mta[(r["route_id"], r["mta_period"])][ph].append((float(r["total_mileage"]), float(r["total_operating_time_h"])))
    mta_rows = []
    for (route, per), d in sorted(mta.items()):
        if d["pre"] and d["post"]:
            pre = sum(m for m, _ in d["pre"]) / sum(h for _, h in d["pre"])
            post = sum(m for m, _ in d["post"]) / sum(h for _, h in d["post"])
            mta_rows.append({"route": route, "mta_period": per, "pre_mph": pre, "post_mph": post,
                             "change_mph": post - pre, "change_pct": 100 * (post - pre) / pre})

    seg_table = []
    for cid, res in seg_results.items():
        allrow = next(c for c in res["comparisons"] if c["time_period"] == "all")
        seg_table.append({"segment": cid, "observed_change_mph": allrow["observed_change_mph"],
                          "predicted_change_mph": allrow["predicted_change_mph"], "error_mph": allrow["error_mph"],
                          "pre_rmse_mph": res["rmse"], "near_best": res["near_best"], "params": res["params"],
                          "fitted_pre_obstruction": res["fitted_pre"]})
    out = {"segments_with_results": len(seg_results), "segments_missing": missing, "groups": rows,
           "segments": seg_table, "mta_route_level_context": mta_rows}
    args.out.write_text(json.dumps(out, indent=1) + "\n")
    print(f"{len(seg_results)} segments, missing {missing}")
    print(f"{'group':<6} {'period':<9} {'obs chg':>8} {'pred chg':>8} {'error':>7} {'obs %':>6} {'pred %':>6}")
    for r in rows:
        print(f"{r['group']:<6} {r['time_period']:<9} {r['observed_change_mph']:>8.3f} {r['predicted_change_mph']:>8.3f} "
              f"{r['error_mph']:>7.3f} {r['observed_change_pct']:>6.2f} {r['predicted_change_pct']:>6.2f}")
    for r in mta_rows:
        print(f"MTA {r['route']} {r['mta_period']}: {r['pre_mph']:.2f} -> {r['post_mph']:.2f} mph ({r['change_pct']:+.2f}%)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
