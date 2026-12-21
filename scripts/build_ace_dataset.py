#!/usr/bin/env python3
"""Build data/ace_m2_m4/ from the raw downloads in data/raw/.

Writes the three loader CSVs (corridors.csv, bus_speeds.csv,
scenario_inputs.csv) plus two context files that the loader ignores:

- warning_period_rates.csv: obstruction rate during the warning period
  (camera_start to enforcement_start), per time period. Used as the
  provisional reference rate for the Option D sweep.
- route_level_speeds.csv: MTA route-level weekday speeds (cudb-vcni), for
  context only. They cover whole routes, not the test segment.

Period definitions and aggregation rules: src/citylab/data/ace_build.py.

Usage:
    .venv/bin/python scripts/build_ace_dataset.py [--raw data/raw] [--out data/ace_m2_m4]
        [--violation-types "MOBILE BUS LANE,MOBILE BUS STOP,MOBILE DOUBLE PARKED"]
        [--exclude-statuses "TECHNICAL ISSUE/OTHER"] [--sumo-config PATH]
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date
from pathlib import Path

from citylab.data.ace_build import (
    OBSTRUCTION_INPUT,
    SegmentDef,
    ViolationFilter,
    aggregate_segment_speeds,
    aggregate_trips,
    count_in_window,
    count_violations,
    input_name_for_type,
    month_period_hours,
    period_hours_in,
    write_csv,
)
from citylab.data.loader import _load_corridors
from citylab.scenario import HEADWAY_INPUT

TEMPLATE = Path("tests/fixtures/ace_m2_m4_template.csv")

# Test segment: southbound 5 Av from the E 72 St timepoint (400124) to the
# W 41 St (400518) or W 42 St (400135) timepoint. M2 ended this pair at 41 St
# until 2024-08 and at 42 St after; M4 uses 41 St throughout. The 72 St to
# 23 St pair seen for M2 in 2024-08 (98 rows) is a different segment and is
# excluded. Latitudes are the timepoint stop coordinates from 58t6-89vi.
SEGMENT = SegmentDef(
    first_stop_lat=40.772446,  # 5 AV/W 72 ST (400124)
    last_stop_lat=40.753191,  # 5 AV/W 41 ST (400518)
    violation_stop_prefix="5 AV/",
    timepoint_pairs={
        "M2": frozenset({("400124", "400518"), ("400124", "400135")}),
        "M4": frozenset({("400124", "400518")}),
    },
)


def _read(path: Path):
    with path.open(newline="", encoding="utf-8") as fh:
        yield from csv.DictReader(fh)


def _csv_list(s: str | None) -> frozenset[str] | None:
    if s is None:
        return None
    return frozenset(x.strip() for x in s.split(",") if x.strip())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--raw", type=Path, default=Path("data/raw"))
    ap.add_argument("--out", type=Path, default=Path("data/ace_m2_m4"))
    ap.add_argument("--violation-types", default=None, help="comma list; default all types")
    ap.add_argument("--exclude-statuses", default="", help="comma list of violation_status values to drop; default none")
    ap.add_argument("--sumo-config", default="", help="path to the SUMO corridor spec JSON, written into corridors.csv")
    args = ap.parse_args(argv)

    manifest = json.loads((args.raw / "manifest.json").read_text())
    files = {f["dataset_id"]: f for f in manifest["files"]}
    stamp = {k: v["downloaded_at"][:10] for k, v in files.items()}

    def src(*ids: str) -> str:
        return "; ".join(f"data.ny.gov {i} downloaded {stamp[i]}" for i in ids)

    (corridor,) = _load_corridors(TEMPLATE)
    flt = ViolationFilter(types=_csv_list(args.violation_types), exclude_statuses=_csv_list(args.exclude_statuses) or frozenset())

    # corridors.csv
    with TEMPLATE.open(newline="", encoding="utf-8") as fh:
        row = next(csv.DictReader(fh))
    row["sumo_config"] = args.sumo_config
    write_csv(args.out / "corridors.csv", list(row), [list(row.values())])

    # bus_speeds.csv
    seg_rows = list(_read(args.raw / files["58t6-89vi"]["file"])) + list(_read(args.raw / files["kufs-yh3x"]["file"]))
    agg = aggregate_segment_speeds(seg_rows, SEGMENT)
    seg_src = {"2024": src("58t6-89vi"), "2025": src("kufs-yh3x"), "2026": src("kufs-yh3x")}
    speed_rows = [
        [corridor.corridor_id, route, month, period, f"{miles / hours:.4f}", seg_src[month[:4]], f"{hours:.3f}"]
        for (route, month, period), (miles, hours) in sorted(agg.items(), key=lambda kv: (kv[0][1], kv[0][2], kv[0][0]))
    ]
    n_speeds = write_csv(
        args.out / "bus_speeds.csv",
        ["corridor_id", "route_id", "month", "time_period", "avg_speed_mph", "source", "bus_hours"],
        speed_rows,
    )

    # scenario_inputs.csv: headway for every month with speeds; obstruction
    # rates for months from the camera start onward
    trips = aggregate_trips(seg_rows, SEGMENT)
    input_rows = []
    for m in sorted({m for _, m, _ in agg}):
        hours = month_period_hours(m)
        for period in ("peak", "off_peak"):
            n = trips.get((m, period), 0.0)
            if n > 0 and hours[period] > 0:
                input_rows.append([corridor.corridor_id, m, period, HEADWAY_INPUT,
                                   f"{hours[period] * 3600.0 / n:.1f}",
                                   seg_src[m[:4]] + f"; {n:.0f} M2+M4 trips over {hours[period]} weekday {period} hours"])
    viol = list(_read(args.raw / files["kh8p-hcbm"]["file"]))
    totals, by_type = count_violations(viol, SEGMENT, flt)
    types = sorted({t for _, _, t in by_type})
    cam = corridor.camera_start
    first_month = f"{cam.year:04d}-{cam.month:02d}"
    months = sorted({m for _, m, _ in agg if m >= first_month})
    for m in months:
        hours = month_period_hours(m, not_before=cam if m == first_month else None)
        for period in ("peak", "off_peak"):
            if hours[period] == 0:
                continue
            vsrc = src("kh8p-hcbm") + f"; {hours[period]} weekday {period} hours"
            input_rows.append([corridor.corridor_id, m, period, OBSTRUCTION_INPUT,
                               f"{totals.get((m, period), 0) / hours[period]:.4f}", vsrc])
            for t in types:
                input_rows.append([corridor.corridor_id, m, period, input_name_for_type(t),
                                   f"{by_type.get((m, period, t), 0) / hours[period]:.4f}", vsrc])
    n_inputs = write_csv(
        args.out / "scenario_inputs.csv",
        ["corridor_id", "month", "time_period", "input_name", "value", "source"],
        input_rows,
    )

    # warning_period_rates.csv
    w_start, w_end = corridor.camera_start, corridor.enforcement_start
    w_counts = count_in_window(viol, SEGMENT, flt, w_start, w_end)
    w_hours = period_hours_in(w_start, w_end)
    write_csv(
        args.out / "warning_period_rates.csv",
        ["corridor_id", "time_period", "window_start", "window_end_exclusive", "violations", "weekday_period_hours",
         "violations_per_hour", "source"],
        [[corridor.corridor_id, p, w_start.isoformat(), w_end.isoformat(), w_counts.get(p, 0), w_hours[p],
          f"{w_counts.get(p, 0) / w_hours[p]:.4f}", src("kh8p-hcbm")] for p in ("peak", "off_peak")],
    )

    # route_level_speeds.csv (context only)
    rl = [r for r in _read(args.raw / files["cudb-vcni"]["file"]) if r["day_type"] == "1"]
    write_csv(
        args.out / "route_level_speeds.csv",
        ["route_id", "month", "mta_period", "average_speed_mph", "total_mileage", "total_operating_time_h", "source"],
        [[r["route_id"], r["month"][:7], r["period"], r["average_speed"], r["total_mileage"],
          r["total_operating_time"], src("cudb-vcni") + "; weekday (day_type 1)"] for r in
         sorted(rl, key=lambda r: (r["month"], r["route_id"], r["period"]))],
    )

    filt = {"violation_types": sorted(flt.types) if flt.types else "all",
            "exclude_statuses": sorted(flt.exclude_statuses)}
    (args.out / "build_info.json").write_text(json.dumps({
        "built_from_manifest_fetched_at": manifest["fetched_at"],
        "violation_filter": filt,
        "segment": {"first_stop_lat": SEGMENT.first_stop_lat, "last_stop_lat": SEGMENT.last_stop_lat,
                    "timepoint_pairs": {k: sorted(map(list, v)) for k, v in SEGMENT.timepoint_pairs.items()}},
    }, indent=2) + "\n")
    print(f"wrote {args.out}: {n_speeds} speed rows, {n_inputs} input rows; violation filter {filt}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
