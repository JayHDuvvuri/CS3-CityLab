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

# Test segment: southbound 5 Av from the E 72 St timepoint. See
# docs/sumo_network_build.md for why this segment was chosen.
SEGMENT_FIRST_TIMEPOINTS = ("400124",)

SEGMENT_COLUMNS = (
    "year, month, timestamp, day_of_week, hour_of_day, route_id, direction, stop_order, "
    "timepoint_stop_id, timepoint_stop_name, timepoint_stop_latitude, timepoint_stop_longitude, "
    "next_timepoint_stop_id, next_timepoint_stop_name, next_timepoint_stop_latitude, "
    "next_timepoint_stop_longitude, road_distance, average_travel_time, average_road_speed, bus_trip_count"
)


def _in(values: tuple[str, ...]) -> str:
    return ",".join(f"'{v}'" for v in values)


def queries(since: str) -> list[dict]:
    routes = _in(ROUTES)
    tps = ",".join(SEGMENT_FIRST_TIMEPOINTS)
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
            "where": f"route_id in({routes}) AND timepoint_stop_id in({tps}) AND timestamp >= '{since}'",
            "order": "timestamp, route_id, hour_of_day, day_of_week, next_timepoint_stop_id",
        },
        {
            "id": "kufs-yh3x",
            "name": "segment_speeds_2025_on",
            "select": SEGMENT_COLUMNS,
            "where": f"route_id in({routes}) AND timepoint_stop_id in({tps})",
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
# (61 St and 52 St, 2017) and just south of it (35 St, 2021).
ATR_WHERE = (
    "boro='Manhattan' AND street='5 AVENUE' AND direction='SB' AND ((fromst='East 52 Street' AND yr=2017) "
    "OR (fromst='East 61 Street' AND yr=2017) OR (fromst='East 35 Street' AND yr=2021))"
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=Path("data/raw"))
    ap.add_argument("--since", default="2024-01-01", help="earliest month/date to fetch (default 2024-01-01)")
    args = ap.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    manifest = {"fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "files": []}
    for q in queries(args.since):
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
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
