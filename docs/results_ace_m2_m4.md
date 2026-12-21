# ACE rediscovery test: M2/M4 midtown segments

Final runs on 2026-12-21. Results files:
`results/ace_rediscovery_M2_M4_5AV_SB.json`,
`results/ace_rediscovery_M2_M4_MADISON_NB.json` (logs next to them).
Every setting is explained in [decisions.md](decisions.md). Full-route
results: [results_full_routes.md](results_full_routes.md).

## What was tested

For each segment, a SUMO model was calibrated on pre-enforcement bus speeds
(2024-08 to 2024-12) and run with post-enforcement inputs (2025-08 to
2025-12): observed headways, ridership-based dwell index, traffic, and
camera-measured obstruction. The predicted change in segment bus speed is
compared with the measured change in MTA segment speeds. Post-period speeds
are not used in calibration.

## Summary

| segment | observed change (all periods) | predicted change (Option C) | error | Option D range (0.5x to 2x) |
|---------|------------------------------:|----------------------------:|------:|----------------------------:|
| 5 Av southbound, 72 St to 41/42 St | +0.036 mph (+0.85%) | +0.184 mph (+4.37%) | +0.148 mph (+3.52 pp) | -0.399 to +0.446 mph |
| Madison Av northbound, 28/32 St to 57/58 St | +0.417 mph (+9.33%) | +0.264 mph (+5.82%) | -0.153 mph (-3.51 pp) | -0.233 to +0.457 mph |

Read with the limitations below. The Option D range shows that the
predicted change depends strongly on the assumed pre-camera obstruction
rate, which is not observed.

## Setup

| item | value |
|------|-------|
| Simulator | SUMO 1.29.0 (eclipse-sumo pip package) |
| Windows | pre 2024-08 to 2024-12, post 2025-08 to 2025-12 (decision 2) |
| Periods | peak = weekdays 07-10 and 16-19; off_peak = weekdays 10-16 |
| Inputs per month and period | headway, dwell index, obstruction (post: camera rate), avenue and cross-street traffic |
| Blockage durations | observed classes: 5 Av 505, 740, 995, 1562, 5103 s (2,840 sightings); Madison 572, 823, 1145, 1798, 5400 s (1,995) |
| Obstruction option | C (pre-period rate fitted per period); D as sensitivity |
| Seeds | 2 per scenario, averaged |
| Grid (5,292 combinations) | dwell per period 50 to 110 s in 10 s steps; background_scale 0.3, 0.6, 0.9; pre-period obstruction 0, 0.5, 1, 2, 4, 8 /h |
| Runtime (10 workers) | 5 Av: 708 s calibration and prediction, 367 s sweep. Madison: 1,203 s and 584 s |

## 5 Av southbound (M2_M4_5AV_SB)

Corridor `M2_M4_5AV_SB`; wall time 707.6 s; seeds 2; 5292 candidates, 0 failed.

| period | observed pre | observed post | observed change | simulated pre | predicted post | predicted change | error |
|--------|-------------:|--------------:|----------------:|--------------:|---------------:|-----------------:|------:|
| off_peak | 3.990 | 4.048 | +0.058 mph (+1.44%) | 3.922 | 4.290 | +0.367 mph (+9.36%) | +0.310 mph (+7.92 pp) |
| peak | 4.529 | 4.543 | +0.015 mph (+0.32%) | 4.482 | 4.483 | +0.000 mph (+0.01%) | -0.014 mph (-0.32 pp) |
| all | 4.260 | 4.296 | +0.036 mph (+0.85%) | 4.202 | 4.386 | +0.184 mph (+4.37%) | +0.148 mph (+3.52 pp) |

Fitted: `bus_dwell_s@peak` = 60, `bus_dwell_s@off_peak` = 80, `background_scale` = 0.3; pre-period obstruction off_peak 4/h, peak 1/h; pre RMSE 0.274 mph.

Near-best fits (within 0.01 mph RMSE): 3.

| parameter | values among near-best fits |
|-----------|------------------------------|
| `bus_dwell_s@peak` | 60 |
| `bus_dwell_s@off_peak` | 70, 80 |
| `background_scale` | 0.3, 0.9 |
| `pre_obstruction_rate:off_peak` | 4 |
| `pre_obstruction_rate:peak` | 1, 2 |

Option D sweep; reference: warning-period violation rate 2025-05-19 to 2025-07-17 (provisional choice) peak 1.629/h, off_peak 2.780/h; wall time 366.6 s.

| multiplier | period | pre rate /h | pre RMSE | observed change | predicted change | error mph | error pp |
|-----------:|--------|------------:|---------:|----------------:|-----------------:|----------:|---------:|
| 0.5 | off_peak | 1.390 | 0.359 | +0.058 | -0.038 | -0.096 | -2.43 |
| 0.5 | peak | 0.814 | 0.359 | +0.015 | -0.760 | -0.775 | -17.59 |
| 0.5 | all |  | 0.359 | +0.036 | -0.399 | -0.435 | -10.49 |
| 1 | off_peak | 2.780 | 0.274 | +0.058 | +0.355 | +0.297 | +7.58 |
| 1 | peak | 1.629 | 0.274 | +0.015 | +0.000 | -0.014 | -0.32 |
| 1 | all |  | 0.274 | +0.036 | +0.178 | +0.141 | +3.37 |
| 2 | off_peak | 5.561 | 0.373 | +0.058 | +0.443 | +0.386 | +10.09 |
| 2 | peak | 3.258 | 0.373 | +0.015 | +0.448 | +0.433 | +10.10 |
| 2 | all |  | 0.373 | +0.036 | +0.446 | +0.410 | +10.10 |

| month | period | observed mph | model mph |
|-------|--------|-------------:|----------:|
| 2024-08 | off_peak | 4.051 | 4.008 |
| 2024-08 | peak | 4.715 | 4.721 |
| 2024-09 | off_peak | 4.047 | 3.821 |
| 2024-09 | peak | 4.624 | 4.392 |
| 2024-10 | off_peak | 4.071 | 3.922 |
| 2024-10 | peak | 4.637 | 4.314 |
| 2024-11 | off_peak | 4.133 | 3.996 |
| 2024-11 | peak | 4.692 | 4.403 |
| 2024-12 | off_peak | 3.649 | 3.866 |
| 2024-12 | peak | 3.976 | 4.581 |
| 2025-08 | off_peak | 4.087 | 4.329 |
| 2025-08 | peak | 4.780 | 4.560 |
| 2025-09 | off_peak | 4.171 | 4.006 |
| 2025-09 | peak | 4.731 | 4.360 |
| 2025-10 | off_peak | 4.208 | 4.085 |
| 2025-10 | peak | 4.813 | 4.323 |
| 2025-11 | off_peak | 4.116 | 4.446 |
| 2025-11 | peak | 4.486 | 4.426 |
| 2025-12 | off_peak | 3.658 | 4.583 |
| 2025-12 | peak | 3.906 | 4.744 |

## Madison Av northbound (M2_M4_MADISON_NB)

Corridor `M2_M4_MADISON_NB`; wall time 1203.4 s; seeds 2; 5292 candidates, 0 failed.

| period | observed pre | observed post | observed change | simulated pre | predicted post | predicted change | error |
|--------|-------------:|--------------:|----------------:|--------------:|---------------:|-----------------:|------:|
| off_peak | 4.437 | 4.819 | +0.382 mph (+8.60%) | 4.576 | 4.491 | -0.085 mph (-1.86%) | -0.467 mph (-10.46 pp) |
| peak | 4.503 | 4.956 | +0.453 mph (+10.05%) | 4.504 | 5.117 | +0.613 mph (+13.61%) | +0.161 mph (+3.56 pp) |
| all | 4.470 | 4.887 | +0.417 mph (+9.33%) | 4.540 | 4.804 | +0.264 mph (+5.82%) | -0.153 mph (-3.51 pp) |

Fitted: `bus_dwell_s@peak` = 80, `bus_dwell_s@off_peak` = 90, `background_scale` = 0.3; pre-period obstruction off_peak 2/h, peak 4/h; pre RMSE 0.186 mph.

Near-best fits (within 0.01 mph RMSE): 1.

Option D sweep; reference: warning-period violation rate 2025-05-19 to 2025-07-17 (provisional choice) peak 1.576/h, off_peak 1.958/h; wall time 583.7 s.

| multiplier | period | pre rate /h | pre RMSE | observed change | predicted change | error mph | error pp |
|-----------:|--------|------------:|---------:|----------------:|-----------------:|----------:|---------:|
| 0.5 | off_peak | 0.979 | 0.258 | +0.382 | -0.247 | -0.628 | -14.32 |
| 0.5 | peak | 0.788 | 0.258 | +0.453 | -0.219 | -0.671 | -14.84 |
| 0.5 | all |  | 0.258 | +0.417 | -0.233 | -0.650 | -14.57 |
| 1 | off_peak | 1.958 | 0.251 | +0.382 | -0.085 | -0.467 | -10.46 |
| 1 | peak | 1.576 | 0.251 | +0.453 | +0.260 | -0.193 | -4.19 |
| 1 | all |  | 0.251 | +0.417 | +0.088 | -0.330 | -7.39 |
| 2 | off_peak | 3.917 | 0.224 | +0.382 | +0.301 | -0.081 | -1.42 |
| 2 | peak | 3.152 | 0.224 | +0.453 | +0.613 | +0.160 | +3.56 |
| 2 | all |  | 0.224 | +0.417 | +0.457 | +0.040 | +1.18 |

| month | period | observed mph | model mph |
|-------|--------|-------------:|----------:|
| 2024-08 | off_peak | 4.805 | 4.843 |
| 2024-08 | peak | 4.901 | 4.885 |
| 2024-09 | off_peak | 4.129 | 4.425 |
| 2024-09 | peak | 4.164 | 4.210 |
| 2024-10 | off_peak | 4.492 | 4.439 |
| 2024-10 | peak | 4.522 | 4.233 |
| 2024-11 | off_peak | 4.515 | 4.605 |
| 2024-11 | peak | 4.540 | 4.563 |
| 2024-12 | off_peak | 4.247 | 4.566 |
| 2024-12 | peak | 4.389 | 4.628 |
| 2025-08 | off_peak | 5.288 | 4.467 |
| 2025-08 | peak | 5.434 | 5.553 |
| 2025-09 | off_peak | 4.487 | 3.826 |
| 2025-09 | peak | 4.460 | 4.031 |
| 2025-10 | off_peak | 5.058 | 4.139 |
| 2025-10 | peak | 5.117 | 4.743 |
| 2025-11 | off_peak | 4.726 | 4.630 |
| 2025-11 | peak | 4.990 | 5.535 |
| 2025-12 | off_peak | 4.537 | 5.392 |
| 2025-12 | peak | 4.778 | 5.721 |

## Observations

- **Observed changes differ by segment.** 5 Av southbound barely changed
  (+0.04 mph); Madison northbound rose 0.42 mph (+9.3%). MTA reports
  ACE routes gaining 5% in speed on average (press release, July 2025).
- **5 Av:** the peak prediction is close (error -0.014 mph); the off-peak
  prediction is too high (+0.367 against +0.058 mph). Calibration fits a
  pre-camera off-peak obstruction rate of 4 per hour against a post-period
  camera rate averaging 1.68 per hour (peak: fitted 1, camera 1.38), and
  the model turns the off-peak difference into a speed gain the data does
  not show.
- **Madison:** the all-period prediction is within 0.15 mph and in the right
  direction, but not period by period: peak is over-predicted (fitted
  pre-camera rate 4 per hour against a camera rate of 1.14) and off-peak is
  predicted as a small loss (fitted 2, camera 1.63) while it gained
  0.38 mph.
- **Identifiability improved.** With blockage durations taken from the
  camera sightings instead of fitted, the near-best set shrank from 17
  (first run) to 3 (5 Av) and 1 (Madison). The pre-period obstruction rate
  is still the dominant uncertainty: across 0.5x to 2x of the
  warning-period rate, the predicted change spans about 0.85 mph on 5 Av
  and 0.69 mph on Madison, larger than either observed change.
- **Grid edge.** `background_scale` was fitted at its lowest value (0.3) on
  both segments; on 5 Av, 0.9 was also a near-best fit, so traffic level is
  weakly identified. Dwell and pre-period obstruction are inside the grid.
- **Months the model cannot follow.** December is slower than the other
  months on both segments; the dwell index (ridership) does not explain it,
  so the model over-predicts December in both windows (for example 5 Av
  peak 2025-12: observed 3.906, model 4.744 mph).

## Sensitivity: nine-month windows (5 Av southbound)

Before the windows were shortened (decision 2), 5 Av was run with pre
2024-08 to 2025-04 and post 2025-08 to 2026-04 (results in
`results/window_9m/`):

Corridor `M2_M4_5AV_SB`; wall time 1281.6 s; seeds 2; 5292 candidates, 0 failed.

| period | observed pre | observed post | observed change | simulated pre | predicted post | predicted change | error |
|--------|-------------:|--------------:|----------------:|--------------:|---------------:|-----------------:|------:|
| off_peak | 4.234 | 4.079 | -0.155 mph (-3.66%) | 4.275 | 5.085 | +0.810 mph (+18.95%) | +0.965 mph (+22.61 pp) |
| peak | 4.808 | 4.614 | -0.194 mph (-4.04%) | 4.765 | 5.245 | +0.480 mph (+10.06%) | +0.674 mph (+14.10 pp) |
| all | 4.521 | 4.347 | -0.174 mph (-3.86%) | 4.520 | 5.165 | +0.645 mph (+14.27%) | +0.819 mph (+18.13 pp) |

The observed change itself depends on the window (-0.174 mph over nine
months, +0.036 over five). The nine-month prediction is far off mainly
because the M2/M4 camera counts collapsed in January and February 2026
(a coverage change, see decision 2), which the model read as clear bus
lanes and turned into a predicted speed of over 6 mph in those months.

## Limitations

- **Test segments only:** two midtown segments (about 1.5 and 1.2 miles).
  Full routes: [results_full_routes.md](results_full_routes.md).
- **Pre-camera obstruction is not observed;** Option C fits it from speeds
  and Option D shows how much the answer depends on it.
- **Camera counts as obstruction measure:** counts depend on camera
  coverage (shown by the 2026 drop) and on MTA's detection rule (more than
  5 minutes, two buses). Short obstructions are not modeled as events.
- **Traffic:** counts are from 2017 to 2021 (5 Av) and a proxy on Madison;
  the fitted level sits at the grid edge.
- **Signals:** 90 s cycle with coordinated offsets, an assumption; NYC DOT
  timings are not public.
- **Seasonality and other changes:** windows are matched by calendar month;
  the model has no input for traffic, construction, weather, or events.
  Congestion pricing began between the windows.
- **Stop patterns:** GTFS from late 2026, assumed for 2024 to 2025.
- **Noise:** 2 seeds per scenario; long blockage classes make single runs
  variable.

## History: first run (single segment, fitted durations)

The first run (5 Av southbound only, nine-month windows, 18 GTFS stops and
2017 traffic counts, but fitted blockage duration, no dwell index, no
cross-street traffic, and default signal timings) predicted +0.064 mph against an observed -0.174 mph
(error +0.238 mph), with 17 near-equal fits. Its output is
`results/ace_rediscovery_M2_M4_5AV_MADISON.json` (corridor id from that
time). The changes since then are listed in decisions 6 to 11.
