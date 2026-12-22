"""Aggregate raw data.ny.gov downloads into the CSVs the loader expects.

Used by scripts/build_ace_dataset.py. Kept in the package so the aggregation
rules are unit tested.

Time periods (CityLab's definition, not MTA's; the MTA route-level speed
dataset does not state its peak hours):

- ``peak``: weekdays, hours starting 07, 08, 09, 16, 17, 18 (7-10 am, 4-7 pm).
- ``off_peak``: weekdays, hours starting 10 to 15 (10 am to 4 pm).
- Weekends and other hours are excluded from both. Public holidays that fall
  on weekdays are not removed.

Speeds: for each route, month, and period, segment speed is total bus-miles
over total bus-hours, where bus-miles = road_distance x bus_trip_count and
bus-hours = average_travel_time x bus_trip_count. The bus-hours are written
as ``bus_hours`` so the loader combines routes the same way.

Headway: weekday period-hours in the month x 3600 / total bus trips on the
segment (M2 and M4 combined) in those hours. ``bus_trip_count`` in the segment
datasets is a monthly total per (day of week, hour).

Obstruction rate: violations whose previous bus stop lies on the test
segment, during the period's hours on weekdays, divided by the number of
weekday period-hours in the month (counting only days on or after the
camera start in the camera-start month). Which violation types and statuses
count is configurable; see docs/obstruction_measure.md.
"""

from __future__ import annotations

import calendar
import csv
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable, Mapping

from citylab.scenario import OBSTRUCTION_INPUT

PERIOD_HOURS: dict[str, frozenset[int]] = {
    "peak": frozenset({7, 8, 9, 16, 17, 18}),
    "off_peak": frozenset({10, 11, 12, 13, 14, 15}),
}
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")


@dataclass(frozen=True)
class SegmentDef:
    """A timepoint-to-timepoint test segment.

    ``timepoint_pairs`` maps route id to the accepted (first, next) timepoint
    stop id pairs. More than one pair is allowed because MTA changed a
    route's end timepoint during the study window.
    """

    first_stop_lat: float
    last_stop_lat: float
    violation_stop_prefix: str
    timepoint_pairs: Mapping[str, frozenset[tuple[str, str]]]


@dataclass(frozen=True)
class ViolationFilter:
    types: frozenset[str] | None = None
    """Violation types to count; None means all."""
    exclude_statuses: frozenset[str] = field(default_factory=frozenset)


def period_of(day_of_week: str, hour: int) -> str | None:
    if day_of_week not in WEEKDAYS:
        return None
    for name, hours in PERIOD_HOURS.items():
        if hour in hours:
            return name
    return None


def month_key(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}"


def period_hours_in(start: date, end_exclusive: date) -> dict[str, int]:
    """Weekday period-hours between two dates."""
    n_weekdays = sum(
        1 for i in range((end_exclusive - start).days) if (start + timedelta(days=i)).weekday() < 5
    )
    return {p: n_weekdays * len(h) for p, h in PERIOD_HOURS.items()}


def month_period_hours(month: str, not_before: date | None = None) -> dict[str, int]:
    y, m = int(month[:4]), int(month[5:7])
    first = date(y, m, 1)
    end = date(y + (m == 12), m % 12 + 1, 1)
    if not_before is not None and not_before > first:
        first = min(not_before, end)
    return period_hours_in(first, end)


def aggregate_segment_speeds(rows: Iterable[Mapping[str, str]], segment: SegmentDef) -> dict[tuple[str, str, str], tuple[float, float]]:
    """(route, month, period) -> (bus_miles, bus_hours)."""
    acc: dict[tuple[str, str, str], list[float]] = defaultdict(lambda: [0.0, 0.0])
    for r in rows:
        route = r["route_id"]
        pair = (r["timepoint_stop_id"], r["next_timepoint_stop_id"])
        if pair not in segment.timepoint_pairs.get(route, ()):
            continue
        period = period_of(r["day_of_week"], int(r["hour_of_day"]))
        if period is None:
            continue
        trips = float(r["bus_trip_count"] or 0)
        if trips <= 0:
            continue
        key = (route, month_key(int(r["year"]), int(r["month"])), period)
        acc[key][0] += float(r["road_distance"]) * trips
        acc[key][1] += float(r["average_travel_time"]) / 60.0 * trips
    return {k: (v[0], v[1]) for k, v in acc.items() if v[1] > 0}


def aggregate_trips(rows: Iterable[Mapping[str, str]], segment: SegmentDef) -> dict[tuple[str, str], float]:
    """(month, period) -> total bus trips on the segment, all segment routes combined."""
    out: dict[tuple[str, str], float] = defaultdict(float)
    for r in rows:
        if (r["timepoint_stop_id"], r["next_timepoint_stop_id"]) not in segment.timepoint_pairs.get(r["route_id"], ()):
            continue
        period = period_of(r["day_of_week"], int(r["hour_of_day"]))
        if period is None:
            continue
        out[(month_key(int(r["year"]), int(r["month"])), period)] += float(r["bus_trip_count"] or 0)
    return dict(out)


def _parse_ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "")[:19])


def on_segment(row: Mapping[str, str], segment: SegmentDef) -> bool:
    name = row.get("stop_name") or ""
    lat = row.get("bus_stop_latitude") or ""
    if not name.startswith(segment.violation_stop_prefix) or not lat:
        return False
    # previous stop at or after the first timepoint and strictly before the last,
    # in travel direction (works for either direction of travel)
    lat_f = float(lat)
    if segment.first_stop_lat >= segment.last_stop_lat:  # southbound
        return segment.last_stop_lat < lat_f <= segment.first_stop_lat
    return segment.first_stop_lat <= lat_f < segment.last_stop_lat


def count_violations(
    rows: Iterable[Mapping[str, str]], segment: SegmentDef, flt: ViolationFilter
) -> tuple[dict[tuple[str, str], int], dict[tuple[str, str, str], int]]:
    """Counts per (month, period), and per (month, period, violation_type)."""
    total: dict[tuple[str, str], int] = defaultdict(int)
    by_type: dict[tuple[str, str, str], int] = defaultdict(int)
    for r in rows:
        if not on_segment(r, segment):
            continue
        if flt.types is not None and r["violation_type"] not in flt.types:
            continue
        if r["violation_status"] in flt.exclude_statuses:
            continue
        ts = _parse_ts(r["first_occurrence"])
        period = period_of(calendar.day_name[ts.weekday()], ts.hour)
        if period is None:
            continue
        m = month_key(ts.year, ts.month)
        total[(m, period)] += 1
        by_type[(m, period, r["violation_type"])] += 1
    return dict(total), dict(by_type)


def count_in_window(
    rows: Iterable[Mapping[str, str]], segment: SegmentDef, flt: ViolationFilter, start: date, end_exclusive: date
) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for r in rows:
        if not on_segment(r, segment):
            continue
        if flt.types is not None and r["violation_type"] not in flt.types:
            continue
        if r["violation_status"] in flt.exclude_statuses:
            continue
        ts = _parse_ts(r["first_occurrence"])
        if not (start <= ts.date() < end_exclusive):
            continue
        period = period_of(calendar.day_name[ts.weekday()], ts.hour)
        if period is not None:
            out[period] += 1
    return dict(out)


def input_name_for_type(violation_type: str) -> str:
    return "violations_" + violation_type.lower().replace(" ", "_") + "_per_hour"


def write_csv(path: Path, header: list[str], rows: Iterable[list[object]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        for row in rows:
            w.writerow(row)
            n += 1
    return n


__all__ = [
    "OBSTRUCTION_INPUT",
    "PERIOD_HOURS",
    "SegmentDef",
    "ViolationFilter",
    "aggregate_segment_speeds",
    "aggregate_trips",
    "count_in_window",
    "count_violations",
    "input_name_for_type",
    "month_period_hours",
    "on_segment",
    "period_hours_in",
    "period_of",
    "write_csv",
]
