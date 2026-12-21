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
| `blockage_sites`         | list of objects   | no       | `{lane, pos}`; where bus-lane obstructions are placed. Required if any obstruction rate is above 0. |
| `bus_headway_s`          | float             | yes      | Seconds between bus departures. |
| `begin_s`, `end_s`       | float             | no       | Departure window for buses and obstructions, default 0 to 3600. |
| `drain_s`                | float             | no       | Extra simulated seconds after `end_s` with no new departures, so late buses finish. Default 0. |
| `background_route_files` | list of paths     | no       | General traffic demand. |
| `default_dwell_s`        | float             | no       | Used only if neither a `bus_dwell_s` scenario input nor a fitted `bus_dwell_s` parameter is given. |
| `blocker_vclass`         | string            | no       | vClass of obstruction vehicles, default `bus` (permitted on bus lanes). |
| `blocker_length_m`       | float             | no       | Obstruction vehicle length, default 6.5. |

Scenario inputs read by the SUMO adapter: `bus_lane_violations_per_hour`
(obstruction events per hour, split evenly across blockage sites),
`bus_dwell_s`, and `bus_headway_s` (overrides the spec's `bus_headway_s`). Fitted parameters it accepts: `blockage_duration_s`,
`bus_dwell_s`, `bus_speed_factor`, `bus_sigma`. Other parameter names are
rejected.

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

## Data still needed (TODO)

Nothing below has been collected. Candidate sources should be checked
before use; none of them have been downloaded or verified in this
repository.

- **M2/M4 template.** `tests/fixtures/ace_m2_m4_template.csv` holds the
  corridors.csv row for 5 Av / Madison Av (M2, M4): camera_start
  2025-05-19 (verified in data.ny.gov data), enforcement_start 2025-07-18
  (press release, not retrievable). See docs/corridor_candidates.md for
  the date discrepancy. The corridor is a working choice, not confirmed.
- **Corridor choice and dates.** One ACE corridor with its route list,
  camera start date, and enforcement start date, with a citation.
  Candidate: MTA announcements of ACE route expansions.
- **Route-level bus speeds** for months before and after enforcement.
  Candidate: MTA bus speed datasets published on data.ny.gov (route-level,
  monthly, by peak/off-peak).
- **Bus-lane obstruction inputs** for both periods. Candidate: the MTA ACE
  violations dataset on data.ny.gov. Known gap: camera-recorded violations
  only exist once cameras are running, so a true pre-camera obstruction
  rate is not observable from ACE data alone. Options include using the
  warning-period rate as the pre value, or an independent field count.
  This choice affects the test and must be documented when made.
- **SUMO network** for the corridor (geometry, signals, stops, bus
  schedules, background demand). Not started.
