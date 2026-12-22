# ACE rediscovery test: M2/M4 full routes

Run on 2026-12-21. Per-segment results: `results/full/<segment>.json`;
route-level aggregation: `results/full_routes_summary.json`
(`scripts/full_routes/aggregate_full_routes.py`). Method and choices:
[decisions.md](decisions.md) sections 2, 9, 10, 11;
build: [sumo_network_build.md](sumo_network_build.md) ("Full-route
segments").

## What was tested

Each M2 and M4 timepoint pair in Manhattan with enough data in both windows
is one SUMO model, calibrated on its own pre-enforcement speeds (2024-08 to
2024-12) and run with its post-enforcement inputs (2025-08 to 2025-12).
Segment results are combined by observed bus-miles into route-direction,
route, and all-segment results. 28 segments are modeled; 2 terminal
segments are excluded (path 1.57 and 1.92 times the MTA road distance).

Compared with the midtown runs ([results_ace_m2_m4.md](results_ace_m2_m4.md)),
these models are lighter: each route is modeled alone on its segment (no
M2/M4 interaction on shared streets), traffic uses the 5 Av counts as a
proxy, one seed per scenario, no Option D sweep.

| item | value |
|------|-------|
| Grid (2,352 combinations per segment) | dwell per period 10, 30, 60, 90, 120, 180, 240 s; background_scale 0.1, 0.3, 0.6; pre-period obstruction 0, 1, 2, 4 /h |
| Seeds | 1 |
| Runtime | 2.0 hours for 28 segments with 10 workers (4.3 min per segment) |

## Results

Route-level rows combine segments by bus-miles; "all" combines periods.
Speeds in mph.

Segments with results: 28; missing: none.

| group | period | observed pre | observed post | observed change | simulated pre | predicted post | predicted change | error |
|-------|--------|-------------:|--------------:|----------------:|--------------:|---------------:|-----------------:|------:|
| ALL | all | 5.178 | 5.221 | +0.044 (+0.84%) | 5.027 | 5.298 | +0.271 (+5.39%) | +0.227 |
| ALL | off_peak | 4.864 | 4.882 | +0.017 (+0.35%) | 4.803 | 4.947 | +0.144 (+3.00%) | +0.127 |
| ALL | peak | 5.480 | 5.551 | +0.071 (+1.29%) | 5.236 | 5.638 | +0.403 (+7.69%) | +0.332 |
| M2 | all | 5.602 | 5.634 | +0.032 (+0.57%) | 5.342 | 5.671 | +0.329 (+6.17%) | +0.298 |
| M2 | off_peak | 5.332 | 5.338 | +0.005 (+0.10%) | 5.073 | 5.310 | +0.237 (+4.67%) | +0.231 |
| M2 | peak | 5.852 | 5.915 | +0.062 (+1.07%) | 5.591 | 6.020 | +0.430 (+7.68%) | +0.367 |
| M2_N | all | 5.624 | 5.665 | +0.041 (+0.72%) | 5.498 | 5.928 | +0.431 (+7.84%) | +0.390 |
| M2_N | off_peak | 5.406 | 5.375 | -0.031 (-0.57%) | 5.240 | 5.485 | +0.244 (+4.66%) | +0.275 |
| M2_N | peak | 5.824 | 5.941 | +0.117 (+2.01%) | 5.737 | 6.374 | +0.636 (+11.09%) | +0.519 |
| M2_S | all | 5.586 | 5.612 | +0.025 (+0.45%) | 5.230 | 5.492 | +0.262 (+5.01%) | +0.237 |
| M2_S | off_peak | 5.277 | 5.309 | +0.032 (+0.61%) | 4.954 | 5.185 | +0.231 (+4.67%) | +0.199 |
| M2_S | peak | 5.874 | 5.896 | +0.022 (+0.37%) | 5.486 | 5.782 | +0.296 (+5.39%) | +0.274 |
| M4 | all | 4.912 | 4.959 | +0.047 (+0.95%) | 4.824 | 5.058 | +0.233 (+4.84%) | +0.186 |
| M4 | off_peak | 4.582 | 4.598 | +0.016 (+0.35%) | 4.630 | 4.714 | +0.085 (+1.83%) | +0.068 |
| M4 | peak | 5.239 | 5.315 | +0.076 (+1.44%) | 5.006 | 5.392 | +0.386 (+7.70%) | +0.310 |
| M4_N | all | 4.946 | 5.010 | +0.064 (+1.30%) | 4.950 | 5.023 | +0.074 (+1.49%) | +0.009 |
| M4_N | off_peak | 4.670 | 4.710 | +0.040 (+0.85%) | 4.767 | 4.868 | +0.101 (+2.12%) | +0.062 |
| M4_N | peak | 5.203 | 5.291 | +0.088 (+1.69%) | 5.114 | 5.160 | +0.046 (+0.91%) | -0.041 |
| M4_S | all | 4.884 | 4.916 | +0.032 (+0.67%) | 4.722 | 5.087 | +0.365 (+7.74%) | +0.333 |
| M4_S | off_peak | 4.512 | 4.509 | -0.003 (-0.06%) | 4.523 | 4.594 | +0.071 (+1.56%) | +0.074 |
| M4_S | peak | 5.272 | 5.336 | +0.064 (+1.22%) | 4.915 | 5.613 | +0.698 (+14.20%) | +0.634 |

| segment | observed change | predicted change | error | pre RMSE | near-best | fitted dwell peak/off-peak | background scale | fitted pre obstruction /h |
|---------|----------------:|-----------------:|------:|---------:|----------:|---------------------------|-----------------:|---------------------------|
| M2_N_01 | -0.092 | +0.216 | +0.308 | 0.297 | 4 | 90 / 120 | 0.3 | off_peak 0, peak 2 |
| M2_N_02 | +0.418 | +0.049 | -0.368 | 0.441 | 16 | 180 / 180 | 0.1 | off_peak 0, peak 0 |
| M2_N_03 | -0.076 | +0.087 | +0.163 | 0.394 | 3 | 60 / 120 | 0.6 | off_peak 0, peak 4 |
| M2_N_04 | -0.188 | -0.167 | +0.021 | 0.360 | 4 | 30 / 60 | 0.6 | off_peak 0, peak 0 |
| M2_N_05 | -0.039 | +1.786 | +1.825 | 0.159 | 1 | 10 / 10 | 0.3 | off_peak 4, peak 4 |
| M2_S_01 | +0.051 | +0.840 | +0.790 | 0.566 | 1 | 60 / 60 | 0.6 | off_peak 4, peak 4 |
| M2_S_02 | -0.043 | +0.000 | +0.043 | 0.812 | 16 | 30 / 30 | 0.1 | off_peak 0, peak 0 |
| M2_S_03 | +0.006 | +0.126 | +0.120 | 0.452 | 3 | 90 / 120 | 0.6 | off_peak 4, peak 0 |
| M2_S_04 | +0.082 | +0.387 | +0.306 | 0.286 | 4 | 90 / 120 | 0.6 | off_peak 0, peak 2 |
| M2_S_05 | +0.047 | +0.258 | +0.211 | 0.367 | 3 | 60 / 60 | 0.6 | off_peak 4, peak 0 |
| M2_S_06 | +0.253 | +0.192 | -0.061 | 0.489 | 4 | 10 / 30 | 0.6 | off_peak 0, peak 0 |
| M4_N_01 | +0.406 | -0.010 | -0.416 | 0.298 | 32 | 60 / 60 | 0.6 | off_peak 0, peak 4 |
| M4_N_02 | -0.169 | -0.012 | +0.157 | 0.489 | 12 | 30 / 60 | 0.3 | off_peak 0, peak 0 |
| M4_N_03 | -0.051 | -0.148 | -0.097 | 0.639 | 1 | 30 / 30 | 0.6 | off_peak 0, peak 0 |
| M4_N_04 | -0.039 | -0.022 | +0.017 | 0.069 | 20 | 30 / 30 | 0.3 | off_peak 2, peak 0 |
| M4_N_05 | -0.127 | -0.264 | -0.136 | 0.293 | 2 | 10 / 10 | 0.6 | off_peak 2, peak 2 |
| M4_N_06 | +0.601 | +0.361 | -0.240 | 0.167 | 1 | 60 / 90 | 0.6 | off_peak 2, peak 4 |
| M4_N_07 | -0.505 | +1.149 | +1.654 | 0.220 | 2 | 10 / 10 | 0.6 | off_peak 4, peak 2 |
| M4_N_08 | +0.186 | +0.108 | -0.078 | 0.237 | 2 | 10 / 10 | 0.6 | off_peak 4, peak 0 |
| M4_S_01 | +0.070 | -0.035 | -0.105 | 0.214 | 4 | 10 / 10 | 0.6 | off_peak 0, peak 0 |
| M4_S_02 | -0.067 | -0.012 | +0.055 | 0.488 | 32 | 30 / 30 | 0.1 | off_peak 4, peak 4 |
| M4_S_03 | +0.006 | -0.171 | -0.177 | 0.230 | 1 | 10 / 60 | 0.6 | off_peak 0, peak 1 |
| M4_S_04 | +0.019 | +1.939 | +1.920 | 0.127 | 2 | 10 / 120 | 0.6 | off_peak 0, peak 1 |
| M4_S_05 | +0.005 | -0.007 | -0.012 | 0.802 | 18 | 30 / 30 | 0.1 | off_peak 0, peak 0 |
| M4_S_06 | +0.007 | +0.019 | +0.012 | 0.272 | 1 | 60 / 30 | 0.1 | off_peak 0, peak 0 |
| M4_S_07 | -0.061 | +1.649 | +1.710 | 0.299 | 3 | 10 / 60 | 0.3 | off_peak 0, peak 4 |
| M4_S_08 | +0.001 | +1.031 | +1.030 | 0.253 | 3 | 30 / 60 | 0.6 | off_peak 4, peak 4 |
| M4_S_09 | +1.048 | +0.005 | -1.043 | 0.432 | 16 | 60 / 60 | 0.1 | off_peak 4, peak 2 |

| MTA route-level (whole route) | period | pre mph | post mph | change |
|------|--------|--------:|---------:|-------:|
| M2 | Off-Peak | 6.456 | 6.330 | -0.126 (-1.95%) |
| M2 | Peak | 5.945 | 5.986 | +0.040 (+0.68%) |
| M4 | Off-Peak | 5.367 | 5.462 | +0.094 (+1.75%) |
| M4 | Peak | 5.497 | 5.574 | +0.077 (+1.40%) |

## Observations

- **Observed change.** Over the modeled segments, M2 and M4 bus speed rose
  0.044 mph (+0.84%) from the 2024 to the 2025 window. MTA's whole-route
  weekday speeds (last table) moved by similar small amounts, -1.95% to
  +1.75% by route and period.
- **Predicted change.** The models predict +0.271 mph (+5.39%) overall, an
  error of +0.227 mph. The prediction is closest for M4 northbound (+0.074
  against +0.064 mph) and furthest for M4 southbound peak (+0.698 against
  +0.064 mph).
- **Most segments are close; a few dominate the error.** 17 of 28 segments
  have an absolute error below 0.25 mph and 4 between 0.25 and 0.5. Six
  have errors of 1 mph or more: M2_N_05, M4_N_07, M4_S_04, M4_S_07, and
  M4_S_08 over-predict by 1.0 to 1.9 mph; M4_S_09 under-predicts by 1.0 mph
  (its end stop moved during the window, so its observed +1.05 mph includes
  a geometry change).
- **Why the large over-predictions happen.** In each of them the fit sits
  on a grid edge: pre-period obstruction at the maximum (4 per hour) in at
  least one period, and dwell at the minimum (10 s) in four of them. The
  model is slower than the observed pre-period speeds for reasons it does
  not represent, calibration attributes the gap to pre-camera obstruction,
  and the much lower post-period camera rate then turns into a large
  predicted gain. This is the Option C failure mode described in
  [obstruction_measure.md](obstruction_measure.md), amplified by proxy
  traffic and lighter calibration.
- **Grid edges.** 13 of 28 segments fit the maximum pre-period obstruction
  rate (4 per hour) in at least one period, and 9 fit the minimum dwell
  (10 s) in at least one period.
- **Identifiability.** 22 of 28 segments have more than one near-best fit
  (median 3, up to 32).
- **Shared segments differ from the midtown models.** For example M4_S_08
  (M4 alone on 5 Av, 72 to 41 St) predicts +1.03 mph, while the midtown
  model of the same street with both routes predicts +0.18 mph. Modeling
  both routes together, with more seeds and the finer grid, gave a much
  closer result there.

## Limitations

All limitations of the midtown runs apply (see
[results_ace_m2_m4.md](results_ace_m2_m4.md)), plus:

- **Traffic proxy** on every segment; most of these streets have no recent
  NYC DOT count.
- **One route per model;** M2 and M4 buses do not interact on shared
  segments.
- **Lighter calibration:** one seed, coarse grid, many fits on grid edges.
- **Path matching:** GTFS shapes snapped to OSM edges; paths are 0.81 to
  1.25 times the MTA road distance, partly because intersections are not
  counted in edge lengths.
- **Terminal segments excluded** (M2 145 St to 168 St, M4 168 St to Cabrini
  Blvd), so the routes are not covered end to end.
- **Timepoint and stop changes** inside the windows (M4_S_09) affect the
  observed change.
