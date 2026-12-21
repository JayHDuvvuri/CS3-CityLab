# Decisions for the M2/M4 ACE rediscovery run

On 2026-12-21 the project owner asked for all open decisions to be made
rather than left open. Each decision below is recorded with the reason and
what changing it would affect. All of them stay configurable.

## 1. Corridor and dates

- **Decision:** M2 and M4, southbound 5 Av test segment from E 72 St to
  W 41/42 St. camera_start 2025-05-19, enforcement_start 2025-07-18.
- **Why:** long pre period with no cameras on the corridor, about 16 months
  of post data, both routes share the segment. 2025-05-19 is the date in
  data.ny.gov ki2b-sg5y and the first day of M2/M4 violation records;
  2025-04-28 (from the original brief) is not supported by the data. The
  fine date matches a 60-day warning period. See
  [corridor_candidates.md](corridor_candidates.md).
- **Changing it:** with camera_start 2025-04-28, April 2025 would become a
  transition month and the pre window would lose it (8 months instead of 9).

## 2. Observation windows (seasonality)

- **Decision:** pre = 2024-08 to 2025-04, post = 2025-08 to 2026-04. Nine
  months each, the same calendar months.
- **Why:** segment speeds are strongly seasonal (fast January to April, slow
  December). The original 16-month windows contained January to April twice
  before and once after, which biases the comparison. Matching calendar
  months removes that imbalance without changing the evaluation method.
- **Changing it:** the full windows give a larger observed drop (peak
  -0.22 mph instead of -0.19). Congestion pricing (from January 2025) still
  covers 4 of 9 pre months and all post months; this is a known limitation.
- Config: `scripts/build_ace_dataset.py --first-month --last-month`.

## 3. Camera-count conversion

- **Decision:** the simulator's obstruction event is defined as a
  camera-detectable obstruction: a vehicle standing in the curb lane long
  enough to be recorded (MTA: more than 5 minutes, seen by two buses). With
  that definition the scale factor between camera counts and simulated
  events is 1, and `blockage_duration_s` is restricted to 300 s or more.
  Shorter obstructions are not modeled as events; their average effect is
  absorbed by the fitted dwell parameters.
- **Counted:** all three violation types (bus stop, bus lane, double
  parked), all statuses except `TECHNICAL ISSUE/OTHER`, which are likely
  false detections. Exempt vehicles (buses, emergency, commercial) still
  physically block the lane, so they count.
- **Why:** there is no data to estimate how many obstructions the cameras
  miss. Defining the model quantity to match what cameras measure avoids
  inventing a factor, at the cost of not modeling short stops.
- **Changing it:** a scale factor above 1 would raise post-period
  obstruction and lower predicted post speeds.
- Config: `scripts/build_ace_dataset.py --violation-types --exclude-statuses`.

## 4. Pre-period obstruction option

- **Decision:** Option C (fit the pre-period rate per time period) is the
  primary run. Option D (sweep at 0.5x, 1x, 2x of a reference) is run as
  the sensitivity check. Option A is used only as D's reference. Option B
  is not possible for M2/M4.
- **Why:** C needs no assumption about pre-camera obstruction; D shows how
  much the answer depends on that assumption.
- Config: `--obstruction-option`, `--pre-obstruction`, `--sweep-reference-file`.

## 5. Reference rate for the sweep

- **Decision:** the warning-period violation rate (2025-05-19 to
  2025-07-17), per period, from `data/ace_m2_m4/warning_period_rates.csv`.
  Labeled provisional in the output.
- **Why:** it is the earliest camera measurement and is counted the same way
  as the post-period input. It likely understates pre-camera obstruction
  because drivers may already respond to cameras and warning notices; the
  2x row covers that direction.

## 6. Model additions found necessary in the end-to-end check

- **General traffic:** a flow on southbound 5 Av at the NYC DOT counted
  volume per period (7ym2-wayt, 61 St and 52 St, 2017) times a fitted
  `background_scale`. Without it, buses pass blockers at no cost.
- **Stops:** all 18 M2/M4 stops on the segment from MTA GTFS (feed
  2026-10-12 to 2027-01-02), with four stopping patterns weighted by
  weekday 7:00 to 19:00 trips. Assumes the stop pattern is the same
  throughout 2024 to 2026.
- **Blockage locations:** weighted by post-period violation locations:
  bus-stop violations just upstream of each stop, bus-lane and
  double-parked violations mid-block.
- **Per-period dwell:** `bus_dwell_s@peak` and `bus_dwell_s@off_peak`, since
  observed off-peak speed is lower than peak and one dwell value cannot
  represent both.

## 7. Network modeling

- NYC DOT "Shared Lane" (72 St to 61 St) modeled as bus-only during the
  simulated hours. OSM lane counts kept; netconvert default signal timings.
- Teleporting is left at the SUMO default (300 s); runs at high background
  volume show a few teleports, which are reported.

## 8. Calibration grid

See [results_ace_m2_m4.md](results_ace_m2_m4.md) for the grid, runtime, and
any changes.
