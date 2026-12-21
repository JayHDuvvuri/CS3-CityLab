#!/usr/bin/env python3
"""Render result JSON files as Markdown tables for the results documents.

Usage:
    .venv/bin/python scripts/report_tables.py rediscovery results/ace_rediscovery_<corridor>.json
    .venv/bin/python scripts/report_tables.py full results/full_routes_summary.json
    .venv/bin/python scripts/report_tables.py stress results/stress_<proposal>.json

Prints Markdown to stdout. Numbers are copied from the JSON without
rounding beyond display precision.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict


def f(x, nd=3, signed=False):
    if x is None:
        return "n/a"
    return f"{x:+.{nd}f}" if signed else f"{x:.{nd}f}"


def rediscovery(d: dict) -> str:
    out = []
    cal = d["calibration"]
    out.append(f"Corridor `{d['corridor_id']}`; wall time {d.get('wall_time_s')} s; seeds {d.get('seeds')}; "
               f"{cal['n_candidates']} candidates, {cal['n_failed_candidates']} failed.\n")
    out.append("| period | observed pre | observed post | observed change | simulated pre | predicted post | predicted change | error |")
    out.append("|--------|-------------:|--------------:|----------------:|--------------:|---------------:|-----------------:|------:|")
    for c in d["comparisons"]:
        out.append(f"| {c['time_period']} | {f(c['observed_pre_mph'])} | {f(c['observed_post_mph'])} | "
                   f"{f(c['observed_change_mph'], signed=True)} mph ({f(c['observed_change_pct'], 2, True)}%) | "
                   f"{f(c['simulated_pre_mph'])} | {f(c['predicted_post_mph'])} | "
                   f"{f(c['predicted_change_mph'], signed=True)} mph ({f(c['predicted_change_pct'], 2, True)}%) | "
                   f"{f(c['error_mph'], signed=True)} mph ({f(c['error_pct_points'], 2, True)} pp) |")
    out.append("")
    out.append("Fitted: " + ", ".join(f"`{k}` = {v:g}" for k, v in cal["params"].items())
               + "; pre-period obstruction " + ", ".join(f"{k} {v:g}/h" for k, v in cal["fitted_pre_obstruction"].items())
               + f"; pre RMSE {cal['rmse_mph']:.3f} mph.\n")
    nb = cal["near_best"]
    spread = defaultdict(set)
    for x in nb:
        for k, v in x.items():
            if k != "rmse_mph":
                spread[k].add(v)
    out.append(f"Near-best fits (within 0.01 mph RMSE): {len(nb)}.")
    if len(nb) > 1:
        out.append("")
        out.append("| parameter | values among near-best fits |")
        out.append("|-----------|------------------------------|")
        for k, vs in spread.items():
            out.append(f"| `{k}` | {', '.join(f'{v:g}' for v in sorted(vs))} |")
    sw = d.get("sensitivity_sweep")
    if sw:
        out.append("")
        out.append(f"Option D sweep; reference: {sw['reference_label']} "
                   + ", ".join(f"{k} {v:.3f}/h" for k, v in sw["reference_rate"].items()) + f"; wall time {sw['wall_time_s']} s.\n")
        out.append("| multiplier | period | pre rate /h | pre RMSE | observed change | predicted change | error mph | error pp |")
        out.append("|-----------:|--------|------------:|---------:|----------------:|-----------------:|----------:|---------:|")
        for r in sw["rows"]:
            rate = "" if r["pre_obstruction_rate"] is None else f"{r['pre_obstruction_rate']:.3f}"
            out.append(f"| {r['multiplier']:g} | {r['time_period']} | {rate} | {r['pre_rmse_mph']:.3f} | "
                       f"{f(r['observed_change_mph'], signed=True)} | {f(r['predicted_change_mph'], signed=True)} | "
                       f"{f(r['error_mph'], signed=True)} | {f(r['error_pct_points'], 2, True)} |")
    months = defaultdict(dict)
    for key, label in (("observed_pre", "obs"), ("simulated_pre", "sim")):
        for x in cal[key]:
            months[(x["month"], x["time_period"])][label] = x["speed_mph"]
    for key, label in (("observed_post", "obs"), ("predicted_post", "sim")):
        for x in d[key]:
            months[(x["month"], x["time_period"])][label] = x["speed_mph"]
    out.append("")
    out.append("| month | period | observed mph | model mph |")
    out.append("|-------|--------|-------------:|----------:|")
    for (m, p), v in sorted(months.items()):
        out.append(f"| {m} | {p} | {f(v.get('obs'))} | {f(v.get('sim'))} |")
    return "\n".join(out)


def full(d: dict) -> str:
    out = [f"Segments with results: {d['segments_with_results']}; missing: {d['segments_missing'] or 'none'}.\n"]
    out.append("| group | period | observed pre | observed post | observed change | simulated pre | predicted post | predicted change | error |")
    out.append("|-------|--------|-------------:|--------------:|----------------:|--------------:|---------------:|-----------------:|------:|")
    for r in d["groups"]:
        out.append(f"| {r['group']} | {r['time_period']} | {f(r['observed_pre_mph'])} | {f(r['observed_post_mph'])} | "
                   f"{f(r['observed_change_mph'], signed=True)} ({f(r['observed_change_pct'], 2, True)}%) | "
                   f"{f(r['simulated_pre_mph'])} | {f(r['predicted_post_mph'])} | "
                   f"{f(r['predicted_change_mph'], signed=True)} ({f(r['predicted_change_pct'], 2, True)}%) | "
                   f"{f(r['error_mph'], signed=True)} |")
    out.append("")
    out.append("| segment | observed change | predicted change | error | pre RMSE | near-best | fitted dwell peak/off-peak | background scale | fitted pre obstruction /h |")
    out.append("|---------|----------------:|-----------------:|------:|---------:|----------:|---------------------------|-----------------:|---------------------------|")
    for s in d["segments"]:
        p = s["params"]
        out.append(f"| {s['segment']} | {f(s['observed_change_mph'], signed=True)} | {f(s['predicted_change_mph'], signed=True)} | "
                   f"{f(s['error_mph'], signed=True)} | {s['pre_rmse_mph']:.3f} | {s['near_best']} | "
                   f"{p.get('bus_dwell_s@peak', 0):g} / {p.get('bus_dwell_s@off_peak', 0):g} | {p.get('background_scale', 0):g} | "
                   + ", ".join(f"{k} {v:g}" for k, v in s["fitted_pre_obstruction"].items()) + " |")
    if d.get("mta_route_level_context"):
        out.append("")
        out.append("| MTA route-level (whole route) | period | pre mph | post mph | change |")
        out.append("|------|--------|--------:|---------:|-------:|")
        for r in d["mta_route_level_context"]:
            out.append(f"| {r['route']} | {r['mta_period']} | {r['pre_mph']:.3f} | {r['post_mph']:.3f} | "
                       f"{r['change_mph']:+.3f} ({r['change_pct']:+.2f}%) |")
    return "\n".join(out)


def stress(d: dict) -> str:
    out = []
    fix = {(r["traffic_factor"], r["level"]): r for r in d["rows_fix"]}
    out.append("| traffic factor | arrivals/h | change: mean mph (se) | change: p90 s/mile | change: buffer | change: bus lane changes/trip | fix: mean mph (se) | fix: p90 s/mile |")
    out.append("|---------------:|-----------:|----------------------:|-------------------:|---------------:|------------------------------:|-------------------:|----------------:|")
    for r in d["rows_change"]:
        x = fix.get((r["traffic_factor"], r["level"]), {})
        se = "" if r.get("speed_se_mph") is None else f" ({r['speed_se_mph']:.2f})"
        sex = "" if x.get("speed_se_mph") is None else f" ({x['speed_se_mph']:.2f})"
        lc = "" if r.get("bus_lane_changes_per_trip") is None else f"{r['bus_lane_changes_per_trip']:.2f}"
        out.append(f"| {r['traffic_factor']:g} | {r['level']:g} | {r['mean_speed_mph']:.2f}{se} | {r['p90_time_per_mile_s']:.0f} | "
                   f"{r['buffer_index']:.2f} | {lc} | {x.get('mean_speed_mph', float('nan')):.2f}{sex} | "
                   f"{x.get('p90_time_per_mile_s', float('nan')):.0f} |")
    out.append("")
    out.append("| traffic factor | threshold without fix (arrivals/h) | threshold with fix | max tested |")
    out.append("|---------------:|-----------------------------------:|-------------------:|-----------:|")
    for c in d["comparison"]:
        a = "no break" if c["threshold_without_fix"] is None else f"{c['threshold_without_fix']:.1f}"
        b = "no break" if c["threshold_with_fix"] is None else f"{c['threshold_with_fix']:.1f}"
        out.append(f"| {c['traffic_factor']:g} | {a} | {b} | {c['max_level_tested']:g} |")
    for title, exps in (("Change", d["explanations_change"]), ("Fix", d["explanations_fix"])):
        for e in exps:
            out.append("")
            out.append(f"**{title}:** {e['summary']}")
            for line in e["chain"]:
                out.append(f"- {line}")
    return "\n".join(out)


def main(argv=None) -> int:
    argv = argv or sys.argv[1:]
    kind, path = argv[0], argv[1]
    d = json.loads(open(path).read())
    print({"rediscovery": rediscovery, "full": full, "stress": stress}[kind](d))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
