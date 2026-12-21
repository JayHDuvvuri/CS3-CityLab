# ACE rediscovery test: M2/M4, southbound 5 Av (72 St to 41/42 St)

Run on 2026-12-21. Full output:
`results/ace_rediscovery_M2_M4_5AV_MADISON.json`; log:
`results/run_m2_m4.log`. The decisions behind every setting are in
[decisions.md](decisions.md).

## What was tested

A SUMO model of the test segment was calibrated on pre-enforcement bus
speeds (2024-08 to 2025-04) and then run with post-enforcement inputs
(2025-08 to 2026-04): observed headways, NYC DOT background traffic, and
camera-measured obstruction rates. The predicted change in segment bus speed
is compared with the measured change in MTA segment speeds. Post-period
speeds are not used in calibration.

## Setup

| item | value |
|------|-------|
| Simulator | SUMO 1.29.0 (eclipse-sumo pip package) |
| Network | OSM extract plus NYC DOT bus-lane patch; 33 route edges, 18 GTFS stops, 4 stopping patterns, 35 weighted blockage sites |
| Observed speeds | MTA segment speeds (58t6-89vi, kufs-yh3x), M2 and M4 combined by bus-hours |
| Periods | peak = weekdays 07-10 and 16-19; off_peak = weekdays 10-16 |
| Obstruction option | C (fit pre-period rate per period); D as sensitivity |
| Seeds | 3 per scenario, averaged |
| Simulated window | 3600 s departures plus 1800 s drain |

Calibration grid (5,184 combinations):

| parameter | candidates |
|-----------|------------|
| `bus_dwell_s@peak` | 50, 60, 70, 80, 90, 100 |
| `bus_dwell_s@off_peak` | 50, 60, 70, 80, 90, 100 |
| `blockage_duration_s` | 300, 600 |
| `background_scale` | 0.5, 0.85 |
| pre-period obstruction, per period (events/h) | 0.5, 1, 2, 4, 8, 16 |

Runtime: 7,776 unique SUMO runs for calibration (repeated runs reused from a
cache) in 2,106 s wall time with 10 parallel workers, about 2.7 s of CPU per
run; total main run 2,115 s; Option D sweep 1,081 s. The grid was set before
the run from a pilot timing and was not changed.

## Calibration result

| parameter | fitted |
|-----------|--------|
| `bus_dwell_s@peak` | 70 s |
| `bus_dwell_s@off_peak` | 80 s |
| `blockage_duration_s` | 600 s |
| `background_scale` | 0.5 |
| pre-period obstruction, peak | 4.0 /h |
| pre-period obstruction, off_peak | 0.5 /h |

Pre-period RMSE: 0.347 mph over 18 month-period targets.

**near_best warning fired.** 17 parameter combinations fit within 0.01 mph
RMSE of the best (0.347 to 0.357 mph). Dwell is pinned (70 s peak, 80 s
off-peak in all 17), but the others are not:

| parameter | values among the 17 near-best fits |
|-----------|-------------------------------------|
| `blockage_duration_s` | 300, 600 |
| `background_scale` | 0.5, 0.85 |
| pre obstruction, peak | 4, 8, 16 /h |
| pre obstruction, off_peak | 0.5, 1, 2, 4 /h |

The pre-period obstruction rate, the quantity Option C relies on, is not
pinned down by the pre-period speeds.

**Grid boundaries.** The fitted off-peak pre-period rate (0.5/h) and
`background_scale` (0.5) are at the lowest candidates. The grid was not
extended.

**Month-to-month fit.** The model varies only through headway between
months, so simulated pre-period speeds are nearly flat (off_peak 4.17 to
4.31 mph, peak 4.74 to 4.90) while observed speeds vary with season
(off_peak 3.65 to 4.69, peak 3.98 to 5.24). Most of the RMSE is this
seasonal variation, which the model has no input for.

**Check at the fitted values** (one seed, months 2025-01 and 2025-10): no
teleports, no vehicles waiting to be inserted, all buses completed.

## Predicted vs observed change (Option C)

| period | observed pre | observed post | observed change | simulated pre | predicted post | predicted change | error |
|--------|-------------:|--------------:|----------------:|--------------:|---------------:|-----------------:|------:|
| off_peak | 4.234 | 4.079 | -0.155 mph (-3.66%) | 4.231 | 4.217 | -0.015 mph (-0.35%) | +0.140 mph (+3.31 pp) |
| peak | 4.808 | 4.614 | -0.194 mph (-4.04%) | 4.824 | 4.966 | +0.142 mph (+2.94%) | +0.336 mph (+6.98 pp) |
| all | 4.521 | 4.347 | -0.174 mph (-3.86%) | 4.528 | 4.591 | +0.064 mph (+1.41%) | +0.238 mph (+5.26 pp) |

Speeds in mph, means over 9 months per period. Error = predicted change
minus observed change.

Measured segment speed fell after enforcement in both periods. The model
predicts a small rise in the peak (fitted pre-period obstruction 4.0/h;
post-period camera rate 0.29 to 1.54/h, mean 0.99/h) and almost no change
off-peak (fitted pre-period 0.5/h; post-period camera rate 0.52 to 1.94/h,
mean 1.29/h). Off-peak, the fitted pre-period rate is below the post-period
camera rate, so the model represents obstruction as having increased there.

Post-period camera rates fall over the window: off-peak from 1.94/h in
2025-08 to 0.97/h in 2026-04, with a low of 0.52/h in 2026-01; peak from
1.54/h to 0.32/h. Both are below the warning-period rate (peak 1.63/h,
off_peak 2.78/h).

## Option D sensitivity sweep

Reference rate: the warning-period violation rate (2025-05-19 to
2025-07-17), peak 1.63/h, off_peak 2.78/h. **This reference is a provisional
choice.** For each multiplier the pre-period rate is fixed and the other
parameters are recalibrated on the same grid.

| multiplier | period | pre rate /h | pre RMSE | observed change | predicted change | error mph | error pp |
|-----------:|--------|------------:|---------:|----------------:|-----------------:|----------:|---------:|
| 0.5 | off_peak | 1.39 | 0.366 | -0.155 | +0.019 | +0.174 | +4.10 |
| 0.5 | peak | 0.81 | 0.366 | -0.194 | -0.042 | +0.152 | +3.20 |
| 0.5 | all | | 0.366 | -0.174 | -0.011 | +0.163 | +3.61 |
| 1 | off_peak | 2.78 | 0.361 | -0.155 | +0.040 | +0.195 | +4.61 |
| 1 | peak | 1.63 | 0.361 | -0.194 | +0.009 | +0.203 | +4.21 |
| 1 | all | | 0.361 | -0.174 | +0.024 | +0.199 | +4.39 |
| 2 | off_peak | 5.56 | 0.352 | -0.155 | +0.060 | +0.215 | +5.10 |
| 2 | peak | 3.26 | 0.352 | -0.194 | +0.141 | +0.335 | +6.96 |
| 2 | all | | 0.352 | -0.174 | +0.101 | +0.275 | +6.10 |

Across 0.5x to 2x of the reference, the predicted all-period change ranges
from -0.011 to +0.101 mph; the observed change (-0.174 mph) is outside that
range. Pre-period fit quality barely changes across the sweep (RMSE 0.352
to 0.366 mph), so the pre-period data does not discriminate between these
assumptions.

## Limitations

- **Test segment only.** About 1.5 miles of southbound 5 Av, not the full
  M2 or M4 routes, and not the northbound Madison Av side.
- **Seasonality and other changes.** Windows are matched by calendar month,
  but the model has no input for seasonal or other period-to-period
  changes (traffic levels, construction, events, ridership). The observed
  change includes any such effect. Congestion pricing (from January 2025)
  covers 4 of 9 pre months and all post months.
- **Camera-count conversion.** The simulator's obstruction event is defined
  as a camera-detectable event (scale 1, duration at least 5 minutes).
  Shorter obstructions are not modeled as events. If cameras record only a
  fraction of real obstructions, post-period obstruction is understated.
- **Identifiability.** The pre-period obstruction rate, blockage duration,
  and background scale are not pinned down by pre-period speeds
  (near_best above). Option C's prediction depends on which of the
  near-equal fits is chosen.
- **Unverified or assumed inputs.** camera_start taken from data (the press
  releases could not be read); enforcement_start from the brief, consistent
  with a 60-day warning period; DOT "Shared Lane" modeled as bus-only;
  GTFS stop patterns from the 2026 schedule assumed for 2024 to 2026;
  background traffic from 2017 counts; netconvert default signal timings;
  OSM lane counts; no right turns across the bus lane; no cross-street
  traffic.
- **Grid.** Two fitted values are on the grid boundary, and the grid is
  coarse (for example dwell in 10 s steps).
- **Stochastic noise.** 3 seeds per scenario. The tie tolerance for
  near_best (0.01 mph) is a reporting threshold, not a noise estimate.
