# Data sources for the M2/M4 ACE test

All datasets are from data.ny.gov (publisher: Metropolitan Transportation
Authority). Metadata was checked through `https://data.ny.gov/api/views/<id>.json`
and rows were fetched through the SODA API with server-side filters by
`scripts/fetch_ace_data.py` on **2026-12-21** (UTC). Raw files are in
`data/raw/` (gitignored) with a `manifest.json` recording each query.
`scripts/build_ace_dataset.py` turns them into `data/ace_m2_m4/`.

## Datasets used

### cudb-vcni: MTA Bus Speeds: Beginning 2015

- Filter: `route_id in('M2','M4') AND month >= '2024-01-01'`. 280 rows,
  2024-01 to 2026-11. (M2/M4 rows exist from 2019-01.)
- Columns used: `month`, `day_type` (1 weekday, 2 weekend), `route_id`,
  `period` (`Peak`, `Off-Peak`; hours not defined in the metadata),
  `average_speed`, `total_mileage`, `total_operating_time`.
- Note: the metadata descriptions of `total_operating_time` and
  `total_mileage` are swapped. The values match the column names
  (`average_speed = total_mileage / total_operating_time`, checked on M4
  2024-03).
- Use: context only (`route_level_speeds.csv`). These are whole-route
  speeds and are not compared with the segment model.

### 58t6-89vi: MTA Bus Route Segment Speeds: 2023 - 2024

- Filter: `route_id in('M2','M4') AND timestamp >= '2024-01-01'` (all
  timepoint pairs, `--all-timepoints`; re-fetched 2026-12-21 08:22 UTC).
  62,265 rows, 2024-01 to 2024-12.
- Columns used: `year`, `month`, `day_of_week`, `hour_of_day`, `route_id`,
  `timepoint_stop_id`, `next_timepoint_stop_id`, `road_distance` (miles),
  `average_travel_time` (minutes), `bus_trip_count`. Stop names and
  coordinates were used to pick the segment.
- Use: pre-period observed speeds.

### kufs-yh3x: MTA Bus Route Segment Speeds: Beginning 2025

- Filter: `route_id in('M2','M4')` (all timepoint pairs). 114,101 rows,
  2025-01 to 2026-11.
- Same columns as 58t6-89vi.
- Use: pre (2025-01 to 2025-04), transition, and post observed speeds.

### kh8p-hcbm: MTA Bus Automated Camera Enforcement Violations: Beginning October 2019

- Filter: `bus_route_id in('M2','M4') AND first_occurrence >= '2024-01-01'`.
  141,109 rows, first record 2025-01-06, last 2026-12-08.
- Columns used: `first_occurrence`, `violation_status`, `violation_type`,
  `bus_route_id`, `stop_name`, `bus_stop_latitude` (the closest previous
  bus stop).
- Types: `MOBILE BUS STOP`, `MOBILE DOUBLE PARKED`, `MOBILE BUS LANE`.
- Statuses (all M2/M4 rows): VIOLATION ISSUED 56,488; TECHNICAL
  ISSUE/OTHER 36,536; EXEMPT - BUS/PARATRANSIT 12,518; DRIVER/VEHICLE
  INFO MISSING 11,130; EXEMPT - COMMERCIAL UNDER 20 9,649; EXEMPT - OTHER
  8,587; EXEMPT - EMERGENCY VEHICLE 6,199; blank 2.
- The dataset does not mark which records fall in the warning period. The
  warning window is taken from the corridor dates.
- Times are treated as local (New York) time. They are not labeled; the
  hourly distribution (low overnight, highest 09:00 to 14:00) is
  consistent with local time.
- Use: post-period obstruction input and the warning-period reference rate.

### ki2b-sg5y: MTA Bus Automated Camera Enforced Routes: Beginning October 2019

- No filter. 102 rows, 2019-10-07 to 2026-12-07.
- Columns used: `route`, `program`, `implementation_date`.
- M2 and M4: ACE, 2025-05-19.
- No ABLE or ACE route runs along 5 Av or Madison Av between 41 St and
  72 St before that date. A violation query on stops named `5 AV...` or
  `MADISON AV...` before 2025-05-19 (from 2023-01) returned only 431 M2
  records from 2025-01-06 to 2025-03-31, none with status VIOLATION ISSUED,
  and 11 M34+ records.
- Use: camera start date.

### kv7t-n8in and gxb3-akrn: MTA Bus Hourly Ridership (2020-2024; Beginning 2025)

- Query: weekday (date_extract_dow 1 to 5) M2 and M4 boardings summed by
  route and hour, one SODA query per month from 2024-01 (aggregating the
  whole table in one query timed out). 1,680 rows, 2024-01 to 2026-11.
  Downloaded 2026-12-21 08:14 UTC.
- Use: `dwell_index` input (boardings per segment trip relative to the
  window mean). These are whole-route boardings in both directions.

### MTA GTFS, Manhattan bus (static)

- http://web.mta.info/developers/data/nyct/bus/google_transit_manhattan.zip,
  feed_version 20261009, valid 2026-10-12 to 2027-01-02. Downloaded
  2026-12-21 06:58 UTC.
- Use: stops, stopping patterns and their weekday 7:00 to 19:00 trip
  shares, and shapes for the full-route paths. The feed is from late 2026;
  the stop patterns are assumed for the whole 2024 to 2026 window.

### NYC Open Data 7ym2-wayt: Automated Traffic Volume Counts

- Rows: southbound 5 Av at E 61 St (2017-11-27 to 12-01) and E 52 St
  (2017-12-11 to 12-15), southbound 5 Av at E 35 St (2021-07), and W 53 St
  westbound at 5 Av (2020-12-07 to 12-11). 2,852 rows (15-minute volumes).
- Checked: no 5 Av count after 2021 and no Madison Av count inside the
  segment after 2017 exists in the dataset; the newest Madison count
  (E 96 St, 2025) is far outside the segment.
- Use: background traffic (mean of the three 5 Av locations) and
  cross-street traffic (W 53 St), both scaled by a fitted
  `background_scale`. Used as a proxy on Madison and on the full routes.

### NYC Open Data ycrg-ses3: Bus Lanes - Local Streets

- 5 Av and Madison Av rows for the midtown segments; all Manhattan rows
  (boro `MAN`) for the full routes. Data dictionary
  Data_Dictionary_BusLanes_LocalStreets.xlsx (attached to the dataset)
  defines Curbside, Offset, Median, Center Running, but not "Shared Lane".

### OpenStreetMap (Overpass API)

- Vehicular highway classes for 40.7400,-73.9900 to 40.7760,-73.9620
  (midtown segments, downloaded 2026-12-21 08:18 UTC) and for the
  full-route bounding box (downloaded 08:27 UTC). Queries in
  `data/raw/osm/*.overpassql`. ODbL.

## Checked and not used

- **6ksi-7cxr** (given as "MTA Bus Speeds, Beginning 2020"): HTTP 404 on
  2026-12-21. The ID does not exist.
- **MTA press releases** (camera and fine dates): HTTP 403 from mta.info;
  read through the Internet Archive instead. See docs/corridor_candidates.md.

## Aggregation (scripts/build_ace_dataset.py)

### Test segment

Southbound 5 Av from the E 72 St timepoint (stop 400124) to the W 41 St
timepoint (400518), or W 42 St (400135) for M2 from 2024-08, when MTA moved
M2's timepoint. Road distance is 1.467 to 1.491 miles depending on route and
month. A 72 St to 23 St pair in M2's 2024-08 data (98 rows) is excluded.

### Time periods (CityLab definition)

| period    | days     | hours (start) |
|-----------|----------|---------------|
| peak      | Mon-Fri  | 07, 08, 09, 16, 17, 18 |
| off_peak  | Mon-Fri  | 10 to 15 |

Weekends and other hours are excluded. Weekday holidays are not removed.
This is not MTA's peak definition, which the speed dataset does not state.

### bus_speeds.csv

Per route, month, and period: bus-miles = `road_distance x bus_trip_count`,
bus-hours = `average_travel_time / 60 x bus_trip_count`, speed = miles /
hours. `bus_hours` is written so the loader combines M2 and M4 as total
miles over total hours (this implements the trip weighting TODO).

### scenario_inputs.csv

For months from the camera start onward: `bus_lane_violations_per_hour`
= violations on the segment in the period's hours on weekdays / weekday
period-hours in the month (only days on or after 2025-05-19 in May 2025).
A violation is on the segment when its stop name starts with `5 AV/` and
its previous-stop latitude is above the 41 St timepoint (40.753191) and at
or below the 72 St timepoint (40.772446). Per-type rates are written as
extra inputs (`violations_mobile_bus_lane_per_hour` and so on); the SUMO
adapter ignores them.

Default counting: all three types and all statuses. Both are configurable
(`--violation-types`, `--exclude-statuses`). Which to count is part of the
open camera-count conversion decision (docs/obstruction_measure.md).

### warning_period_rates.csv

Same counting over 2025-05-19 to 2025-07-17 (42 weekdays, 264 period-hours
each): peak 488 violations (1.85/h), off-peak 827 (3.13/h).

## Observations relevant to the test

- **Observed segment speed fell** from the pre to the post period (pre
  2024-01 to 2025-04, post 2025-08 to 2026-11, combined M2/M4): peak 4.92
  to 4.70 mph, off-peak 4.29 to 4.13 mph (unweighted means over months).
- **Seasonality.** Segment speeds are highest in January to April and lowest
  in December (for example peak 3.98 mph in 2024-12 and 3.91 in 2025-12).
  The pre window contains January to April twice and the post window once,
  which biases the pre mean upward. The evaluation method compares period
  means and does not adjust for this.
- **Congestion pricing** in Manhattan below 60 St started in January 2025
  (general knowledge, not checked against a source here). Part of the
  segment (60 St to 41 St) is in that zone, and the pre window spans the
  start. Segment speeds show no jump at January 2025 (peak 5.35 mph in
  2024-01, 5.19 in 2025-01), but an effect cannot be ruled out.
