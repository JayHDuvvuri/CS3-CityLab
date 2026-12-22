#!/usr/bin/env python3
"""Build data/ace_m2_m4/ from the raw downloads in data/raw/, one corridor per segment in config/segments_m2_m4.json.

Writes the three loader CSVs (corridors.csv, bus_speeds.csv,
scenario_inputs.csv) plus two context files that the loader ignores:

- warning_period_rates_<corridor_id>.csv: obstruction rate during the warning period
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
from citylab.data.ace_build import PERIOD_HOURS
from citylab.scenario import BACKGROUND_INPUT, CROSS_STREET_INPUT, DWELL_INDEX_INPUT, HEADWAY_INPUT

CONFIG = Path("config/segments_m2_m4.json")


def segment_def(cfg: dict) -> SegmentDef:
    return SegmentDef(
        first_stop_lat=cfg["first_stop_lat"],
        last_stop_lat=cfg["last_stop_lat"],
        violation_stop_prefix=cfg["violation_stop_prefix"],
        timepoint_pairs={r: frozenset(tuple(p) for p in pairs) for r, pairs in cfg["timepoint_pairs"].items()},
    )


def ridership_by_period(path: Path) -> dict[tuple[str, str], float]:
    """(month, period) -> weekday M2+M4 boardings (whole routes, both directions)."""
    from collections import defaultdict as _dd

    out: dict[tuple[str, str], float] = _dd(float)
    for r in json.loads(path.read_text()):
        h = int(r["hh"])
        for p, hs in PERIOD_HOURS.items():
            if h in hs:
                out[(r["month"], p)] += float(r["r"])
    return dict(out)


def background_volume(path: Path, locations: list[tuple[str, str]], downloaded: str) -> tuple[dict[str, float], str]:
    """Weekday vehicles per hour per period, averaged over count days and locations.

    NYC DOT 7ym2-wayt rows are 15-minute volumes. The counts predate the study
    window (2017); the fitted background_scale parameter absorbs the level.
    """
    import datetime as _dt
    from collections import defaultdict as _dd

    rows = json.loads(path.read_text())
    per_loc = {}
    detail = []
    for street, loc in locations:
        hourly = _dd(float)
        days = set()
        for r in rows:
            if r["street"] != street or r["fromst"] != loc:
                continue
            d = _dt.date(int(r["yr"]), int(r["m"]), int(r["d"]))
            if d.weekday() >= 5:
                continue
            days.add(d)
            hourly[int(r["hh"])] += float(r["vol"])
        if not days:
            raise SystemExit(f"no weekday NYC DOT counts for {street!r} at {loc!r}")
        loc = f"{street} at {loc}"
        per_loc[loc] = {p: sum(hourly[h] for h in hs) / len(days) / len(hs) for p, hs in PERIOD_HOURS.items()}
        detail.append(f"{loc} {min(days)}..{max(days)} ({len(days)} weekdays)")
    out = {p: sum(v[p] for v in per_loc.values()) / len(per_loc) for p in PERIOD_HOURS}
    return out, f"NYC Open Data 7ym2-wayt downloaded {downloaded}; mean of " + "; ".join(detail)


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
    ap.add_argument("--config", type=Path, default=CONFIG)
    ap.add_argument("--violation-types", default=None, help="comma list; default all types")
    ap.add_argument("--exclude-statuses", default="TECHNICAL ISSUE/OTHER",
                    help="comma list of violation_status values to drop (default: TECHNICAL ISSUE/OTHER)")
    ap.add_argument("--sumo-dir", default="data/sumo", help="corridor specs are <sumo-dir>/<corridor_id>/spec.json")
    ap.add_argument("--first-month", default="2024-08", help="first month of speeds kept (default 2024-08)")
    ap.add_argument("--last-month", default="2025-12", help="last month of speeds kept (default 2025-12)")
    ap.add_argument("--exclude-months", default="2025-01,2025-02,2025-03,2025-04",
                    help="months dropped inside the range (default 2025-01..2025-04, so pre = 2024-08..2024-12 "
                         "matches post = 2025-08..2025-12; see docs/decisions.md section 2)")
    args = ap.parse_args(argv)

    config = json.loads(args.config.read_text())
    manifest = json.loads((args.raw / "manifest.json").read_text())
    files = {f["dataset_id"]: f for f in manifest["files"]}
    stamp = {k: v["downloaded_at"][:10] for k, v in files.items()}

    def src(*ids: str) -> str:
        return "; ".join(f"data.ny.gov {i} downloaded {stamp[i]}" for i in ids)

    template = Path(config["corridor_template"])
    (base_corridor,) = _load_corridors(template)
    with template.open(newline="", encoding="utf-8") as fh:
        template_row = next(csv.DictReader(fh))
    flt = ViolationFilter(types=_csv_list(args.violation_types), exclude_statuses=_csv_list(args.exclude_statuses) or frozenset())
    seg_rows = list(_read(args.raw / files["58t6-89vi"]["file"])) + list(_read(args.raw / files["kufs-yh3x"]["file"]))
    seg_src = {"2024": src("58t6-89vi"), "2025": src("kufs-yh3x"), "2026": src("kufs-yh3x")}
    viol = list(_read(args.raw / files["kh8p-hcbm"]["file"]))
    atr = args.raw / files["7ym2-wayt"]["file"]
    rides = ridership_by_period(args.raw / files["kv7t-n8in+gxb3-akrn"]["file"])
    rides_src = f"data.ny.gov kv7t-n8in and gxb3-akrn downloaded {stamp['kv7t-n8in+gxb3-akrn']}"
    cam, enf = base_corridor.camera_start, base_corridor.enforcement_start
    cam_month = f"{cam.year:04d}-{cam.month:02d}"

    def locs(items: list[str]) -> list[tuple[str, str]]:
        return [tuple(x.split("|", 1)) for x in items]  # type: ignore[misc]

    corridor_rows, speed_rows, input_rows, info = [], [], [], {}
    for scfg in config["segments"]:
        cid = scfg["corridor_id"]
        seg = segment_def(scfg)
        row = dict(template_row)
        row.update(corridor_id=cid, corridor_name=scfg["corridor_name"],
                   sumo_config=f"{args.sumo_dir}/{cid}/spec.json")
        corridor_rows.append(list(row.values()))
        header = list(row)

        excluded = {m.strip() for m in args.exclude_months.split(",") if m.strip()}
        agg = {k: v for k, v in aggregate_segment_speeds(seg_rows, seg).items()
               if args.first_month <= k[1] <= args.last_month and k[1] not in excluded}
        months = sorted({m for _, m, _ in agg})
        for (route, month, period), (miles, hours) in sorted(agg.items(), key=lambda kv: (kv[0][1], kv[0][2], kv[0][0])):
            speed_rows.append([cid, route, month, period, f"{miles / hours:.4f}", seg_src[month[:4]], f"{hours:.3f}"])

        trips = aggregate_trips(seg_rows, seg)
        background, bg_src = background_volume(atr, locs(scfg["atr_locations"]), stamp["7ym2-wayt"])
        cross, cross_src = background_volume(atr, locs(scfg["atr_cross_locations"]), stamp["7ym2-wayt"])
        # dwell index: boardings per segment trip, relative to the window mean for the period
        per_trip = {(m, p): rides[(m, p)] / trips[(m, p)] for m in months for p in PERIOD_HOURS
                    if trips.get((m, p)) and rides.get((m, p))}
        mean_per_trip = {p: sum(v for (m, q), v in per_trip.items() if q == p) / sum(1 for (m, q) in per_trip if q == p)
                         for p in PERIOD_HOURS}
        for m in months:
            hours = month_period_hours(m)
            for period in ("peak", "off_peak"):
                input_rows.append([cid, m, period, BACKGROUND_INPUT, f"{background[period]:.1f}", bg_src])
                input_rows.append([cid, m, period, CROSS_STREET_INPUT, f"{cross[period]:.1f}", cross_src])
                n = trips.get((m, period), 0.0)
                if n > 0 and hours[period] > 0:
                    input_rows.append([cid, m, period, HEADWAY_INPUT, f"{hours[period] * 3600.0 / n:.1f}",
                                       seg_src[m[:4]] + f"; {n:.0f} M2+M4 trips over {hours[period]} weekday {period} hours"])
                if (m, period) in per_trip:
                    input_rows.append([cid, m, period, DWELL_INDEX_INPUT,
                                       f"{per_trip[(m, period)] / mean_per_trip[period]:.4f}",
                                       rides_src + f"; {rides[(m, period)]:.0f} weekday {period} boardings / {n:.0f} segment trips, "
                                       f"relative to the {args.first_month}..{args.last_month} mean"])
        totals, by_type = count_violations(viol, seg, flt)
        types = sorted({t for _, _, t in by_type})
        for m in [m for m in months if m >= cam_month]:
            hours = month_period_hours(m, not_before=cam if m == cam_month else None)
            for period in ("peak", "off_peak"):
                if hours[period] == 0:
                    continue
                vsrc = src("kh8p-hcbm") + f"; {hours[period]} weekday {period} hours"
                input_rows.append([cid, m, period, OBSTRUCTION_INPUT, f"{totals.get((m, period), 0) / hours[period]:.4f}", vsrc])
                for t in types:
                    input_rows.append([cid, m, period, input_name_for_type(t),
                                       f"{by_type.get((m, period, t), 0) / hours[period]:.4f}", vsrc])

        w_counts = count_in_window(viol, seg, flt, cam, enf)
        w_hours = period_hours_in(cam, enf)
        write_csv(
            args.out / f"warning_period_rates_{cid}.csv",
            ["corridor_id", "time_period", "window_start", "window_end_exclusive", "violations", "weekday_period_hours",
             "violations_per_hour", "source"],
            [[cid, p, cam.isoformat(), enf.isoformat(), w_counts.get(p, 0), w_hours[p],
              f"{w_counts.get(p, 0) / w_hours[p]:.4f}", src("kh8p-hcbm")] for p in ("peak", "off_peak")],
        )
        info[cid] = {"first_stop_lat": seg.first_stop_lat, "last_stop_lat": seg.last_stop_lat,
                     "timepoint_pairs": {k: sorted(map(list, v)) for k, v in seg.timepoint_pairs.items()},
                     "months": [months[0], months[-1]], "speed_rows": sum(1 for r in speed_rows if r[0] == cid)}

    write_csv(args.out / "corridors.csv", header, corridor_rows)
    n_speeds = write_csv(args.out / "bus_speeds.csv",
                         ["corridor_id", "route_id", "month", "time_period", "avg_speed_mph", "source", "bus_hours"],
                         speed_rows)
    n_inputs = write_csv(args.out / "scenario_inputs.csv",
                         ["corridor_id", "month", "time_period", "input_name", "value", "source"], input_rows)
    old = args.out / "warning_period_rates.csv"
    if old.exists():
        old.unlink()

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
        "config": str(args.config),
        "window": [args.first_month, args.last_month], "excluded_months": args.exclude_months,
        "violation_filter": filt,
        "segments": info,
    }, indent=2) + "\n")
    print(f"wrote {args.out}: {n_speeds} speed rows, {n_inputs} input rows; violation filter {filt}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
