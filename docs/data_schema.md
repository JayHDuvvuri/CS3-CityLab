# Data schema

CityLab reads one directory holding three CSV files. Each file has a header
row and UTF-8 text. Extra columns are allowed and ignored. Blank lines are
skipped. Every row has a `source` column recording where the value came from.

The loader is `citylab.data.load_corridor_dataset(data_dir, corridor_id)`.
Validation errors report `file:line`.

No real data is committed to this repository. The only data present is a
synthetic test fixture in `tests/fixtures/synthetic_corridor/`, which is
labeled as such.

## corridors.csv

One row per corridor.

| column              | type                  | required | notes |
|---------------------|-----------------------|----------|-------|
| `corridor_id`       | string                | yes      | Unique key. |
| `corridor_name`     | string                | yes      | Human-readable name. |
| `route_ids`         | `;`-separated strings | yes      | Bus routes whose speeds describe this corridor. |
| `camera_start`      | date `YYYY-MM-DD`     | no       | Date cameras began operating (warning period start). Defaults to `enforcement_start`. |
| `enforcement_start` | date `YYYY-MM-DD`     | yes      | Date fines began. Must be on or after `camera_start`. |
| `sumo_config`       | path                  | no       | JSON SUMO corridor spec (see below). The adapter generates the `.sumocfg` per run. |
| `source`            | string                | yes      | Citation for the dates and route list. |

### Pre / post classification

Each observation month is classified relative to the corridor dates:

- **pre**: the whole month is before `camera_start`.
- **post**: the whole month is on or after `enforcement_start`.
- **transition**: everything else, including the warning period. Transition
  months are loaded but not used for calibration or evaluation.

### SUMO corridor spec (JSON)

Read by `citylab.adapters.SumoCorridorSpec.from_json`. Relative paths are
resolved against the JSON file's directory.

| key                      | type              | required | notes |
|--------------------------|-------------------|----------|-------|
| `net_file`               | path              | yes      | SUMO `.net.xml` for the corridor. |
| `bus_route_edges`        | list of edge ids  | yes      | Bus path in travel order. |
| `bus_stops`              | list of objects   | no       | `{id, lane, start_pos, end_pos}`; lane ids are `<edge>_<index>`. |
| `blockage_sites`         | list of objects   | no       | `{lane, pos, weight}`; where obstructions are placed; the rate is split by weight (default 1). Required if any obstruction rate is above 0. |
| `blockage_durations`     | list of objects   | no       | `{duration_s, share}` classes; used when `blockage_duration_s` is not a parameter. |
| `bus_services`           | list of objects   | no       | `{id, stop_ids, share}` stopping patterns; each runs at `headway / share`. Default: one service using every stop. |
| `background_route_edges` | list of edge ids  | no       | Path of general traffic; default `bus_route_edges`. |
| `cross_routes`           | list of edge lists| no       | Cross-street through paths; each gets the cross-street volume. |
| `additional_files`       | list of paths     | no       | Extra SUMO additional files (e.g. coordinated signal offsets). |
| `loading_sites`          | list of objects   | no       | `{lane, pos, weight}` sites of a proposed curb change (stress tests). |
| `bus_headway_s`          | float             | yes      | Seconds between bus departures. |
| `begin_s`, `end_s`       | float             | no       | Departure window for buses and obstructions, default 0 to 3600. |
| `drain_s`                | float             | no       | Extra simulated seconds after `end_s` with no new departures, so late buses finish. Default 0. |
| `background_route_files` | list of paths     | no       | General traffic demand. |
| `default_dwell_s`        | float             | no       | Used only if neither a `bus_dwell_s` scenario input nor a fitted `bus_dwell_s` parameter is given. |
| `blocker_vclass`         | string            | no       | vClass of obstruction vehicles, default `bus` (permitted on bus lanes). |
| `blocker_length_m`       | float             | no       | Obstruction vehicle length, default 6.5. |

Scenario inputs read by the SUMO adapter:

| input | meaning |
|-------|---------|
| `bus_lane_violations_per_hour` | obstruction events per hour, split across blockage sites by weight |
| `bus_dwell_s` | dwell per stop (overrides the fitted parameter) |
| `dwell_index` | multiplier on dwell for the month and period (default 1) |
| `bus_headway_s` | combined headway of the modeled routes (overrides the spec value) |
| `background_veh_per_hour` | general traffic along the avenue, times `background_scale` |
| `cross_street_veh_per_hour` | general traffic on each cross route, times `background_scale` |
| `loading_events_per_hour`, `loading_duration_s` | use of a proposed curb change (stress tests) |

Fitted parameters it accepts: `blockage_duration_s`, `bus_dwell_s`,
`bus_speed_factor`, `bus_sigma`, `background_scale`. Other parameter names
are rejected. Calibration also accepts `name@period` for a parameter that
applies to one time period only.

## bus_speeds.csv

Observed average bus speed. One row per route, month, and time period.

| column          | type            | required | notes |
|-----------------|-----------------|----------|-------|
| `corridor_id`   | string          | yes      | Must match `corridors.csv`. Rows for other corridors are ignored. |
| `route_id`      | string          | yes      | Must be listed in the corridor's `route_ids`. |
| `month`         | `YYYY-MM`       | yes      | |
| `time_period`   | string          | yes      | Free label, e.g. `peak`, `off_peak`. Must match `scenario_inputs.csv`. |
| `avg_speed_mph` | float           | yes      | In (0, 60]. |
| `source`        | string          | yes      | |
| `bus_hours`     | float           | no       | Total bus operating hours behind the speed. If present, must be present on every row of the corridor. |

`(route_id, month, time_period)` must be unique. Route-level speeds are
combined into a corridor-level speed per `(month, time_period)` as total
bus-miles over total bus-hours when `bus_hours` is given, otherwise with an
unweighted mean.

## scenario_inputs.csv

Observed conditions passed to the simulator for a given month and time
period. These are measured inputs, not fitted parameters. Long format: one
row per input value.

| column          | type      | required | notes |
|-----------------|-----------|----------|-------|
| `corridor_id`   | string    | yes      | |
| `month`         | `YYYY-MM` | yes      | |
| `time_period`   | string    | yes      | |
| `input_name`    | string    | yes      | e.g. `bus_lane_violations_per_hour`. Names must be understood by the adapter in use. |
| `value`         | float     | yes      | |
| `source`        | string    | yes      | |

Every post `(month, time_period)` that has speed observations must have
scenario inputs, including `bus_lane_violations_per_hour`. Pre-period
inputs are required only by the `observed` obstruction option. Under the
default `fit_pre` option the pre-period obstruction rate is fitted, and any
pre-period `bus_lane_violations_per_hour` value is ignored. See the module
docstring of `citylab/calibration.py`.

## Data status

Real data is in the repository for M2/M4, aggregated (raw downloads stay in
`data/raw/`, gitignored). Sources and download dates:
[data_sources.md](data_sources.md).

- `data/ace_m2_m4/`: the two midtown segments (`M2_M4_5AV_SB`,
  `M2_M4_MADISON_NB`), built by `scripts/build_ace_dataset.py` from
  `config/segments_m2_m4.json`, with `warning_period_rates_<corridor>.csv`
  for the Option D reference.
- `data/ace_m2_m4_full/`: 28 full-route segments, built by
  `scripts/full_routes/build_full_routes.py data`.
- `tests/fixtures/ace_m2_m4_template.csv`: the corridor dates and sources
  used for every M2/M4 corridor row.

Still not available: a pre-camera obstruction measure (no camera records
exist before 2025-05-19; handled by obstruction options C and D), recent
traffic counts on most streets (proxies documented in docs/decisions.md),
and NYC DOT signal timings.
