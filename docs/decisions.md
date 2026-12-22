# Decisions for the M2/M4 ACE rediscovery run

On 2026-12-21 the project owner asked for all open decisions to be made
rather than left open. Each decision below is recorded with the reason and
what changing it would affect. All of them stay configurable.

## 1. Corridor and dates

- **Decision:** M2 and M4. camera_start 2025-05-19, enforcement_start
  2025-07-18. Segments: southbound 5 Av (E 72 St to W 41/42 St) and
  northbound Madison Av (E 28/32 St to E 57/58 St) at full detail, plus the
  full routes as one model per route and timepoint pair (section 10).
- **Why:** long pre period with no cameras on the corridor, about 16 months
  of post data, both routes share the midtown segments. The fine date is
  confirmed by the MTA press release (read through the Internet Archive).
  The warning period was announced for 2025-04-28, but the enforced-routes
  dataset (ki2b-sg5y) and the violation records show it began 2025-05-19,
  exactly 60 days before fines. See [corridor_candidates.md](corridor_candidates.md).
- **Changing it:** with camera_start 2025-04-28, April 2025 would become a
  transition month and the pre window would lose it (8 months instead of 9).

## 2. Observation windows (seasonality and camera coverage)

- **Decision:** pre = 2024-08 to 2024-12, post = 2025-08 to 2025-12. Five
  months each, the same calendar months.
- **Why, seasonality:** segment speeds are strongly seasonal (fast January
  to April, slow December). Windows must cover the same calendar months.
- **Why, camera coverage:** an earlier choice used nine months each
  (2024-08 to 2025-04 and 2025-08 to 2026-04). In January and February 2026,
  M2 and M4 camera records fell 65 to 80% (M2: 8,461 in 2025-08, 1,881 in
  2026-02; M4: 3,928 and 696) and only partly recovered in March and April,
  while system-wide ACE records stayed between about 215,000 and 280,000 a
  month and other routes (M15+, M101, B44+, M14+, BX12+) show no such drop
  (checked on data.ny.gov kh8p-hcbm, 2026-12-21). Observed M2/M4 speeds did
  not change in those months. The drop therefore reflects fewer camera
  passes on M2/M4, not less obstruction, and the post-period obstruction
  input (camera counts, decision 3) is not valid for those months. The
  window ends in 2025-12, and the pre window is matched to it.
- **Changing it:** the nine-month result for 5 Av is kept in
  `results/window_9m/` and reported in docs/results_ace_m2_m4.md as a
  sensitivity case. The observed change itself depends on the window
  (5 Av peak: -0.19 mph over nine months, +0.02 mph over five).
- Congestion pricing (from January 2025) is outside the pre window and
  inside the post window; this is a known limitation.
- Config: `scripts/build_ace_dataset.py --first-month --last-month
  --exclude-months`; `PRE`/`POST` in the full-route scripts.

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
  2025-07-17), per period and segment, from
  `data/ace_m2_m4/warning_period_rates_<corridor>.csv`.
  Labeled provisional in the output.
- **Why:** it is the earliest camera measurement and is counted the same way
  as the post-period input. It likely understates pre-camera obstruction
  because drivers may already respond to cameras and warning notices; the
  2x row covers that direction.

## 6. Model additions found necessary in the end-to-end check

- **General traffic:** a flow along the modeled avenue at the NYC DOT
  counted volume per period times a fitted `background_scale`. Without it,
  buses pass blockers at no cost. Counts: 5 Av southbound at 61 St and
  52 St (2017) and 35 St (2021, the newest 5 Av count in 7ym2-wayt). No
  Madison count exists in the segment since 2017, so Madison uses the same
  counts as a proxy, with its own fitted scale.
- **Cross-street traffic:** through traffic on every cross street at a
  signalized junction, at the W 53 St count (2020, the newest cross-street
  count next to the segments), scaled by the same `background_scale`.
- **Stops:** all M2/M4 stops on the segment from MTA GTFS (feed 2026-10-12
  to 2027-01-02), with each stopping pattern weighted by its weekday 7:00 to
  19:00 trips. Assumes the stop patterns held throughout 2024 to 2026.
- **Blockage locations:** weighted by post-period violation locations:
  bus-stop violations just upstream of each stop, bus-lane and
  double-parked violations mid-block.
- **Per-period dwell:** `bus_dwell_s@peak` and `bus_dwell_s@off_peak`, since
  observed off-peak speed differs from peak and one dwell value cannot
  represent both.

## 7. Network modeling

- NYC DOT "Shared Lane" modeled as bus-only during the simulated hours.
  NYC DOT does not define the type (data dictionary and bus lane pages
  checked); NYC rules let traffic enter any bus lane to turn right within
  200 feet, which is not modeled. Lane widths ("Double") are honored.
- OSM lane counts kept.
- **Signals:** a 90 s cycle (typical for Manhattan avenues) with offsets
  coordinated for the bus direction by SUMO's tlsCoordinator. NYC DOT does
  not publish signal timings; this is an assumption, not data.
- Each segment network is rebuilt from netconvert plain files with its
  bus-lane patch, so lane-to-lane connections respect bus-only lanes, and
  every route edge pair is checked for bus and car connections.
- Teleporting is left at the SUMO default (300 s).

## 8. Seasonal input (dwell index)

- **Decision:** a `dwell_index` input per month and period: M2+M4 weekday
  boardings (data.ny.gov kv7t-n8in and gxb3-akrn) per segment bus trip,
  relative to the window mean for that period. Dwell = fitted dwell x index.
- **Why:** ridership is an observed, month-varying quantity with a direct
  physical effect on bus speed (boarding time). It ranges about 0.85 to
  1.16. It does not explain the December slowdown (December's index is
  below 1), which is likely traffic and pedestrians; that remains outside
  the model.
- **Changing it:** removing it (index 1) returns to the earlier,
  month-invariant dwell.

## 9. Blockage duration (rate versus duration)

- **Decision:** blockage duration is no longer fitted. It is taken from the
  ACE records: the gap between a violation's first and second sighting is a
  lower bound on how long the vehicle stood there; 300 s is added for the
  unseen time before the first and after the second bus (about one
  headway). The post-period gaps on each segment are split into five
  quantile classes; each blocker draws its duration from them.
- **Why:** with duration fitted, speed data could not separate the
  obstruction rate from the blockage duration (the near_best warning in
  the first run). Using observed durations removes that degree of freedom.
- **Values (5 Av):** 503, 743, 1012, 1555, 4806 s (median gaps 203, 443,
  712, 1255, 4506 s). The longest class is capped at the 5400 s simulated
  time on Madison.
- **Changing it:** `--unseen-time-s` and `--duration-classes` in
  `scripts/sumo/build_corridor_spec.py`.

## 10. Full routes

- **Decision:** one model per route, direction, and MTA timepoint pair, 30
  candidate segments (pairs with at least 7 of 9 pre and 7 of 9 post
  months; pairs are grouped when they share one timepoint and the other
  end is within 200 m, so a timepoint moved by a block does not split a
  segment). 28 are built; 2 terminal segments are excluded because the GTFS
  path is 1.57 and 1.92 times the MTA road distance (terminal loops that
  changed during the window).
- Path: the GTFS shape, snapped every 100 m to direction-consistent bus
  edges and joined by bus shortest paths. Bus lanes: NYC DOT ycrg-ses3 for
  Manhattan, matched by geometry and DOT travel direction.
- Traffic: the 5 Av counts are used as a proxy on every full-route
  segment, because most of these streets have no usable recent count.
  `background_scale` is fitted per segment.
- Each route is modeled alone per segment (no M2/M4 bus interaction on
  shared segments).
- Calibration is lighter than for the midtown segments (one seed, coarser
  grid, no Option D sweep) to keep compute to about 2.5 hours.

## 11. Calibration grids

- Midtown segments: dwell per period 50 to 110 s in 10 s steps,
  `background_scale` 0.3, 0.6, 0.9, pre-period obstruction 0, 0.5, 1, 2, 4,
  8 per hour, 2 seeds. The low edges were extended below the first run's
  fitted boundary values (0.5).
- Full routes: dwell per period 10, 30, 60, 90, 120, 180, 240 s,
  `background_scale` 0.1, 0.3, 0.6, pre-period obstruction 0, 1, 2, 4 per
  hour, 1 seed. Dwell was extended to 240 s after limited-stop segments
  could not reach observed speeds at 120 s.

## 12. Stress test (next milestone)

- **Reliability criterion:** reliability breaks when mean bus speed falls
  more than 10%, or the 90th percentile of bus travel time per mile rises
  more than 20%, relative to the no-change baseline at the same traffic
  level. Both limits are configurable.
- **Loading vehicle dwell:** 600 s per arrival at a proposed site, an
  assumption (the observed ACE blockage gaps have a median of about 700 s).
- **Seeds:** 12 per level, pooled; the standard error of mean speed is
  reported because long ACE blockages make single runs noisy.
- **Example proposal:** hypothetical, labeled as such in the proposal file
  and results; it is not a real NYC DOT or MTA proposal.
