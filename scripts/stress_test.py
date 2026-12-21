#!/usr/bin/env python3
"""Stress-test a proposed curb change on a calibrated corridor and retest a fix.

Usage:
    .venv/bin/python scripts/stress_test.py config/proposals/<proposal>.json [--out results/stress_<name>.json] [--workers 10]

The proposal file names the corridor, the calibration results to take
parameters from (results of scripts/run_ace_rediscovery.py), the base month
and period whose observed inputs define conditions, the change and a fix
(simulator locations), the use levels to sweep (arrivals per hour), traffic
factors (multipliers on the calibrated background_scale), seeds, and the
reliability criterion. See citylab.stress.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from citylab.adapters import SumoAdapter, SumoCorridorSpec
from citylab.calibration import params_for
from citylab.data import load_corridor_dataset
from citylab.scenario import Scenario
from citylab.stress import (
    CurbChange,
    ReliabilityCriterion,
    compare_fix,
    explain,
    find_thresholds,
    rows_as_dicts,
    stress_sweep,
)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("proposal", type=Path)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--workers", type=int, default=10)
    args = ap.parse_args(argv)
    prop = json.loads(args.proposal.read_text())
    ds = load_corridor_dataset(prop["data_dir"], prop["corridor_id"])
    cal = json.loads(Path(prop["calibration_results"]).read_text())["calibration"]
    period = prop["base"]["period"]
    params = params_for(cal["params"], period)
    inputs = ds.inputs_for(prop["base"]["month"], period)
    scenario = Scenario(prop["corridor_id"], "stress-base", inputs)
    adapter = SumoAdapter(spec=SumoCorridorSpec.from_json(ds.corridor.sumo_config), diagnostics=True)
    change, fix = CurbChange.from_dict(prop["change"]), CurbChange.from_dict(prop["fix"])
    criterion = ReliabilityCriterion(**prop.get("criterion", {}))
    kw = dict(levels=prop["levels"], traffic_factors=prop["traffic_factors"], seeds=prop["seeds"], workers=args.workers)

    t0 = time.monotonic()
    rows_change = stress_sweep(adapter, scenario, params, change, **kw)
    rows_fix = stress_sweep(adapter, scenario, params, fix, **kw)
    wall = time.monotonic() - t0
    th_change = find_thresholds(rows_change, criterion)
    th_fix = find_thresholds(rows_fix, criterion)
    explanations = [explain(rows_change, t, change) for t in th_change]
    explanations_fix = [explain(rows_fix, t, fix) for t in th_fix]
    cmp = compare_fix(rows_change, rows_fix, change, fix, criterion)

    out = args.out or Path("results") / f"stress_{args.proposal.stem}.json"
    report = {
        "proposal": str(args.proposal), "note": prop.get("note", ""),
        "corridor_id": prop["corridor_id"], "base": prop["base"], "inputs": inputs, "params": params,
        "criterion": criterion.__dict__, "wall_time_s": round(wall, 1),
        "change": prop["change"], "fix": prop["fix"],
        "rows_change": rows_as_dicts(rows_change), "rows_fix": rows_as_dicts(rows_fix),
        "thresholds_change": [t.__dict__ for t in th_change], "thresholds_fix": [t.__dict__ for t in th_fix],
        "explanations_change": explanations, "explanations_fix": explanations_fix,
        "comparison": cmp.thresholds,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, default=list) + "\n")

    print(f"{change.name}\n")
    print(f"{'traffic':>7} {'level/h':>7} {'speed mph':>9} {'+/- se':>6} {'p90 s/mi':>8} {'buffer':>6} {'bus LC/trip':>11}   | fix: speed  p90")
    fixed = {(r.traffic_factor, r.level): r for r in rows_fix}
    for r in rows_change:
        f = fixed.get((r.traffic_factor, r.level))
        lc = "" if r.bus_lane_changes_per_trip is None else f"{r.bus_lane_changes_per_trip:.2f}"
        se = "" if r.speed_se_mph is None else f"{r.speed_se_mph:.2f}"
        print(f"{r.traffic_factor:>7g} {r.level:>7g} {r.mean_speed_mph:>9.2f} {se:>6} {r.p90_time_per_mile_s:>8.0f} "
              f"{r.buffer_index:>6.2f} {lc:>11}   | {f.mean_speed_mph:>9.2f} {f.p90_time_per_mile_s:>5.0f}")
    print()
    for e in explanations:
        print(e["summary"])
        for line in e["chain"]:
            print("  -", line)
    print("\nFix comparison (threshold, arrivals/hour; None = no break within the levels tested):")
    for c in cmp.thresholds:
        print(f"  traffic {c['traffic_factor']:g}: without fix {c['threshold_without_fix']}, with fix "
              f"{c['threshold_with_fix']} (max tested {c['max_level_tested']:g})")
    print(f"\nWrote {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
