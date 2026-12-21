"""Aggregation rules for the ACE dataset build. All rows here are SYNTHETIC."""

from __future__ import annotations

from datetime import date

import pytest

from citylab.data.ace_build import (
    SegmentDef,
    ViolationFilter,
    aggregate_segment_speeds,
    count_in_window,
    count_violations,
    month_period_hours,
    period_of,
)

SEG = SegmentDef(
    first_stop_lat=40.77,
    last_stop_lat=40.75,
    violation_stop_prefix="5 AV/",
    timepoint_pairs={"R1": frozenset({("A", "B")}), "R2": frozenset({("A", "B"), ("A", "C")})},
)


def seg_row(route="R1", nxt="B", dow="Monday", hour=8, dist=1.0, minutes=12.0, trips=10, year=2024, month=3):
    return {
        "route_id": route, "timepoint_stop_id": "A", "next_timepoint_stop_id": nxt, "day_of_week": dow,
        "hour_of_day": str(hour), "road_distance": str(dist), "average_travel_time": str(minutes),
        "bus_trip_count": str(trips), "year": str(year), "month": str(month),
    }


def viol(ts="2025-08-04T08:30:00.000", lat="40.76", name="5 AV/W 50 ST", vtype="MOBILE BUS LANE", status="VIOLATION ISSUED"):
    return {"first_occurrence": ts, "bus_stop_latitude": lat, "stop_name": name, "violation_type": vtype,
            "violation_status": status}


def test_period_of():
    assert period_of("Monday", 7) == "peak"
    assert period_of("Friday", 18) == "peak"
    assert period_of("Tuesday", 10) == "off_peak"
    assert period_of("Tuesday", 15) == "off_peak"
    assert period_of("Tuesday", 19) is None
    assert period_of("Saturday", 8) is None


def test_speed_is_miles_over_hours_weighted_by_trips():
    rows = [
        seg_row(dist=1.0, minutes=12.0, trips=10),  # 10 mi in 2 h
        seg_row(hour=17, dist=1.0, minutes=20.0, trips=30),  # 30 mi in 10 h
        seg_row(hour=12, trips=5),  # off-peak, separate
        seg_row(dow="Sunday"),  # excluded
        seg_row(nxt="Z"),  # wrong pair, excluded
        seg_row(trips=0),  # no trips, excluded
    ]
    agg = aggregate_segment_speeds(rows, SEG)
    miles, hours = agg[("R1", "2024-03", "peak")]
    assert (miles, hours) == pytest.approx((40.0, 12.0))
    assert set(agg) == {("R1", "2024-03", "peak"), ("R1", "2024-03", "off_peak")}


def test_alternate_timepoint_pair_accepted_per_route():
    agg = aggregate_segment_speeds([seg_row(route="R2", nxt="C"), seg_row(route="R1", nxt="C")], SEG)
    assert set(agg) == {("R2", "2024-03", "peak")}


def test_month_period_hours():
    # March 2024 has 21 weekdays
    assert month_period_hours("2024-03") == {"peak": 21 * 6, "off_peak": 21 * 6}
    # from Monday 2025-05-19: 10 weekdays to end of May
    assert month_period_hours("2025-05", not_before=date(2025, 5, 19)) == {"peak": 60, "off_peak": 60}


def test_count_violations_filters():
    rows = [
        viol(),
        viol(ts="2025-08-04T12:00:00.000"),  # off-peak
        viol(ts="2025-08-09T08:30:00.000"),  # Saturday, excluded
        viol(lat="40.74"),  # south of segment end
        viol(lat="40.75"),  # at the last timepoint: violation is past the segment, excluded
        viol(lat="40.77"),  # at the first timepoint: included
        viol(name="MADISON AV/E 50 ST"),  # other avenue
        viol(vtype="MOBILE BUS STOP"),
        viol(status="TECHNICAL ISSUE/OTHER"),
    ]
    totals, by_type = count_violations(rows, SEG, ViolationFilter())
    assert totals == {("2025-08", "peak"): 4, ("2025-08", "off_peak"): 1}
    assert by_type[("2025-08", "peak", "MOBILE BUS STOP")] == 1
    only_lane = ViolationFilter(types=frozenset({"MOBILE BUS LANE"}), exclude_statuses=frozenset({"TECHNICAL ISSUE/OTHER"}))
    totals, _ = count_violations(rows, SEG, only_lane)
    assert totals[("2025-08", "peak")] == 2


def test_count_in_window():
    rows = [viol(ts="2025-05-19T08:00:00.000"), viol(ts="2025-07-18T08:00:00.000"), viol(ts="2025-07-17T11:00:00.000")]
    assert count_in_window(rows, SEG, ViolationFilter(), date(2025, 5, 19), date(2025, 7, 18)) == {"peak": 1, "off_peak": 1}


def test_aggregate_trips_combines_routes():
    from citylab.data.ace_build import aggregate_trips

    rows = [seg_row(trips=10), seg_row(route="R2", nxt="C", trips=5), seg_row(hour=12, trips=3), seg_row(nxt="Z", trips=99)]
    assert aggregate_trips(rows, SEG) == {("2024-03", "peak"): 15.0, ("2024-03", "off_peak"): 3.0}


def test_on_segment_northbound():
    from citylab.data.ace_build import on_segment

    nb = SegmentDef(first_stop_lat=40.744, last_stop_lat=40.763, violation_stop_prefix="MADISON AV/", timepoint_pairs={})
    row = {"stop_name": "MADISON AV/E 40 ST", "bus_stop_latitude": "40.744"}
    assert on_segment(row, nb)  # at the first timepoint
    assert not on_segment({**row, "bus_stop_latitude": "40.763"}, nb)  # at the last: past the segment
    assert not on_segment({**row, "bus_stop_latitude": "40.740"}, nb)
    assert not on_segment({**row, "stop_name": "5 AV/E 40 ST"}, nb)
