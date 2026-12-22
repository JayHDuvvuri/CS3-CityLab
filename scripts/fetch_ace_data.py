#!/usr/bin/env python3
"""Download the M2/M4 rows needed for the ACE rediscovery test from data.ny.gov.

Uses the SODA API with server-side filters, so only M2/M4 rows (and, for the
segment speed datasets, only the test segment's first timepoint) are
downloaded. Output goes to data/raw/ (gitignored) as CSV, plus a manifest
recording each query, the download time, and the row count.

Usage:
    .venv/bin/python scripts/fetch_ace_data.py [--out data/raw] [--since 2024-01-01]
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = "https://data.ny.gov/resource/{id}.csv"
PAGE = 50_000
USER_AGENT = "citylab-ace-fetch/0.1"

ROUTES = ("M2", "M4")

# First timepoints of every test segment in config/segments_m2_m4.json.
CONFIG = Path("config/segments_m2_m4.json")


def segment_first_timepoints(config: Path = CONFIG) -> tuple[str, ...]:
    cfg = json.loads(config.read_text())
    return tuple(sorted({p[0] for sg in cfg["segments"] for pairs in sg["timepoint_pairs"].values() for p in pairs}))

SEGMENT_COLUMNS = (
    "year, month, timestamp, day_of_week, hour_of_day, route_id, direction, stop_order, "
    "timepoint_stop_id, timepoint_stop_name, timepoint_stop_latitude, timepoint_stop_longitude, "
    "next_timepoint_stop_id, next_timepoint_stop_name, next_timepoint_stop_latitude, "
    "next_timepoint_stop_longitude, road_distance, average_travel_time, average_road_speed, bus_trip_count"
)


def _in(values: tuple[str, ...]) -> str:
    return ",".join(f"'{v}'" for v in values)


def queries(since: str, all_timepoints: bool = False) -> list[dict]:
    routes = _in(ROUTES)
    tps = ",".join(segment_first_timepoints())
    tp_filter = "" if all_timepoints else f" AND timepoint_stop_id in({tps})"
    return [
        {
            "id": "cudb-vcni",
            "name": "route_speeds",
            "select": "*",
            "where": f"route_id in({routes}) AND month >= '{since}'",
            "order": "month, route_id, period, day_type",
        },
        {
            "id": "58t6-89vi",
            "name": "segment_speeds_2023_2024",
            "select": SEGMENT_COLUMNS,
            "where": f"route_id in({routes}){tp_filter} AND timestamp >= '{since}'",
            "order": "timestamp, route_id, hour_of_day, day_of_week, next_timepoint_stop_id",
        },
        {
            "id": "kufs-yh3x",
            "name": "segment_speeds_2025_on",
            "select": SEGMENT_COLUMNS,
            "where": f"route_id in({routes}){tp_filter}",
            "order": "timestamp, route_id, hour_of_day, day_of_week, next_timepoint_stop_id",
        },
        {
            "id": "kh8p-hcbm",
            "name": "violations",
            "select": (
                "violation_id, first_occurrence, last_occurrence, violation_status, violation_type, "
                "bus_route_id, violation_latitude, violation_longitude, stop_id, stop_name, "
                "bus_stop_latitude, bus_stop_longitude"
            ),
            "where": f"bus_route_id in({routes}) AND first_occurrence >= '{since}'",
            "order": "violation_id",
        },
        {
            "id": "ki2b-sg5y",
            "name": "enforced_routes",
            "select": "*",
            "where": None,
            "order": "implementation_date, route",
        },
    ]


def fetch_csv(dataset_id: str, params: dict, retries: int = 3) -> str:
    url = BASE.format(id=dataset_id) + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                return resp.read().decode("utf-8")
        except Exception as exc:  # noqa: BLE001
            if attempt == retries - 1:
                raise RuntimeError(f"failed to fetch {url}: {exc}") from exc
            time.sleep(5 * (attempt + 1))
    raise AssertionError("unreachable")


def fetch_all(q: dict, out: Path) -> int:
    header: list[str] | None = None
    n = 0
    with out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        offset = 0
        while True:
            params = {"$select": q["select"], "$order": q["order"], "$limit": PAGE, "$offset": offset}
            if q["where"]:
                params["$where"] = q["where"]
            rows = list(csv.reader(io.StringIO(fetch_csv(q["id"], params))))
            if not rows:
                break
            page_header, body = rows[0], rows[1:]
            if header is None:
                header = page_header
                writer.writerow(header)
            elif page_header != header:
                raise RuntimeError(f"{q['id']}: header changed between pages")
            writer.writerows(body)
            n += len(body)
            print(f"  {q['id']}: {n} rows", file=sys.stderr)
            if len(body) < PAGE:
                break
            offset += PAGE
    return n


NYC_ATR = "https://data.cityofnewyork.us/resource/7ym2-wayt.json"
# NYC DOT automated traffic counts on southbound 5 Av inside the test segment
# (61 St and 52 St, 2017) and just south of it (35 St, 2021, the newest on 5 Av).
# Plus the newest cross-street count next to the segment (W 53 St at 5 Av,
# 2020), used for cross-street traffic.
ATR_WHERE = (
    "boro='Manhattan' AND ((street='5 AVENUE' AND direction='SB' AND ((fromst='East 52 Street' AND yr=2017) "
    "OR (fromst='East 61 Street' AND yr=2017) OR (fromst='East 35 Street' AND yr=2021))) "
    "OR (street='WEST 53 STREET' AND fromst='5 Avenue' AND yr=2020))"
)
GTFS_URL = "http://web.mta.info/developers/data/nyct/bus/google_transit_manhattan.zip"


def fetch_extra(out: Path) -> list[dict]:
    """NYC DOT traffic counts and the MTA Manhattan bus GTFS."""
    files = []
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    url = NYC_ATR + "?" + urllib.parse.urlencode({"$where": ATR_WHERE, "$limit": 50000})
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=300) as resp:
        data = resp.read()
    (out / "nycdot").mkdir(exist_ok=True)
    (out / "nycdot" / "atr_5av_7ym2-wayt.json").write_bytes(data)
    files.append({"dataset_id": "7ym2-wayt", "file": "nycdot/atr_5av_7ym2-wayt.json", "where": ATR_WHERE,
                  "rows": len(json.loads(data)), "downloaded_at": started})
    import zipfile
    req = urllib.request.Request(GTFS_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=300) as resp:
        blob = resp.read()
    gtfs = out / "gtfs"
    gtfs.mkdir(exist_ok=True)
    (gtfs / "google_transit_manhattan.zip").write_bytes(blob)
    with zipfile.ZipFile(gtfs / "google_transit_manhattan.zip") as z:
        z.extractall(gtfs / "manhattan")
    files.append({"dataset_id": "mta-gtfs-manhattan-bus", "file": "gtfs/manhattan", "url": GTFS_URL,
                  "downloaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return files


RIDERSHIP = (("kv7t-n8in", "2020", "2025-01"), ("gxb3-akrn", "2025-01", "9999"))


def fetch_ridership(out: Path, since: str) -> dict:
    """Weekday M2/M4 boardings per route, month, and hour, one query per month.

    Server-side aggregation over the whole table times out, so each month is
    requested separately (date_extract_dow 1 to 5 = Monday to Friday).
    """
    rows = []
    year, month = int(since[:4]), int(since[5:7])
    today = datetime.now(timezone.utc)
    started = today.isoformat(timespec="seconds")
    while (year, month) < (today.year, today.month):
        start = f"{year:04d}-{month:02d}-01T00:00:00"
        ny, nm = (year + (month == 12), month % 12 + 1)
        end = f"{ny:04d}-{nm:02d}-01T00:00:00"
        ds = next(d for d, lo, hi in RIDERSHIP if lo <= start[:7] < hi)
        q = ("SELECT bus_route, date_extract_hh(transit_timestamp) as hh, sum(ridership) as r "
             f"WHERE bus_route in({_in(ROUTES)}) AND transit_timestamp >= '{start}' AND transit_timestamp < '{end}' "
             "AND date_extract_dow(transit_timestamp) between 1 and 5 GROUP BY bus_route, hh")
        url = f"https://data.ny.gov/resource/{ds}.json?" + urllib.parse.urlencode({"$query": q})
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=300) as resp:
            for r in json.loads(resp.read()):
                rows.append({"dataset_id": ds, "month": f"{year:04d}-{month:02d}", **r})
        year, month = ny, nm
    (out / "ridership").mkdir(exist_ok=True)
    (out / "ridership" / "m2_m4_weekday_hourly.json").write_text(json.dumps(rows))
    return {"dataset_id": "kv7t-n8in+gxb3-akrn", "file": "ridership/m2_m4_weekday_hourly.json",
            "rows": len(rows), "downloaded_at": started}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=Path("data/raw"))
    ap.add_argument("--since", default="2024-01-01", help="earliest month/date to fetch (default 2024-01-01)")
    ap.add_argument("--all-timepoints", action="store_true",
                    help="fetch segment speeds for every M2/M4 timepoint pair (full routes), not only the configured segments")
    args = ap.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    manifest = {"fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "files": []}
    for q in queries(args.since, args.all_timepoints):
        path = args.out / f"{q['name']}_{q['id']}.csv"
        print(f"fetching {q['id']} -> {path}", file=sys.stderr)
        started = datetime.now(timezone.utc)
        n = fetch_all(q, path)
        manifest["files"].append({
            "dataset_id": q["id"],
            "file": path.name,
            "select": q["select"],
            "where": q["where"],
            "rows": n,
            "downloaded_at": started.isoformat(timespec="seconds"),
        })
    manifest["files"].extend(fetch_extra(args.out))
    manifest["files"].append(fetch_ridership(args.out, args.since))
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
