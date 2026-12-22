# CityLab

CityLab is a validation and stress-testing layer for proposed street and curb
changes.

Street designs are usually reviewed one domain at a time: traffic, transit,
safety, curb use, and emergency access. A design can pass each of those reviews
and still fail where the domains interact, for example when a new loading zone
pushes delivery vehicles into a bus lane at certain hours. CityLab is meant to
test a proposed change across those interactions.

## Current scope

Given a proposed curb or loading change on a bus corridor, CityLab should:

1. find the conditions under which bus reliability breaks,
2. explain the threshold and the causal chain that leads to it, and
3. retest the corridor after a fix is applied.

### Design constraints

- CityLab runs on top of existing traffic microsimulators through an adapter
  interface. SUMO is the first target; Vissim may follow. CityLab does not
  implement its own traffic simulation.
- A language model may be used only as an interface layer: translating a
  described design change into a scenario, and explaining results. The core
  calibration, prediction, and evaluation logic does not depend on one.

## First milestone: ACE rediscovery test

New York City's Automated Camera Enforcement (ACE) program puts cameras on
buses to ticket vehicles blocking bus lanes. Bus speeds on enforced corridors
have been measured before and after enforcement began.

The first milestone checks whether a model calibrated only on
pre-enforcement conditions can predict the post-enforcement change in bus
speed on one ACE corridor:

1. Load corridor configuration and observed bus speeds (CSV).
2. Calibrate a small set of simulator parameters against the
   pre-enforcement observations.
3. Run the calibrated model with post-enforcement inputs to predict bus
   speeds after enforcement.
4. Compare the predicted change in speed with the measured change and report
   the error.

If the predicted change is close to the measured change, that is evidence the
modeling chain can reproduce a known real-world effect before it is used on
proposals whose outcome is unknown.

### M2/M4 runs

The rediscovery test has been run on M2/M4:

- **Midtown segments** at full detail: southbound 5 Av (E 72 St to W 41/42 St)
  and northbound Madison Av (E 28/32 St to E 57/58 St), with the Option D
  sensitivity sweep. Results: [docs/results_ace_m2_m4.md](docs/results_ace_m2_m4.md).
- **Full routes**: 28 timepoint-pair segments covering most of both routes
  in Manhattan, aggregated to route level. Results:
  [docs/results_full_routes.md](docs/results_full_routes.md).

Every modeling and data decision: [docs/decisions.md](docs/decisions.md).

Headline numbers (pre 2024-08 to 2024-12, post 2025-08 to 2025-12; change
in bus speed; see the results documents for the caveats):

| scope | observed | predicted (Option C) | error |
|-------|---------:|---------------------:|------:|
| 5 Av southbound, 72 to 41/42 St | +0.036 mph | +0.184 mph | +0.148 mph |
| Madison Av northbound, 28/32 to 57/58 St | +0.417 mph | +0.264 mph | -0.153 mph |
| Full routes, 28 segments, M2 and M4 | +0.044 mph | +0.271 mph | +0.227 mph |

The prediction depends strongly on the unobserved pre-camera obstruction
rate (Option D spans about 0.7 to 0.85 mph on the midtown segments), and on
the full routes a few segments whose fits sit on grid edges account for most
of the error.

## Second milestone: stress-testing a proposed curb change

`citylab.stress` and `scripts/stress_test.py` take a calibrated corridor and
a proposed curb or loading change, sweep how heavily the change is used at
several traffic levels, find the level at which bus reliability breaks
(configurable criterion), explain the causal chain from simulator
diagnostics without a language model, and rerun with a candidate fix.
Example (hypothetical proposal): [docs/results_stress_test.md](docs/results_stress_test.md).

## Using the web app

`scripts/app.py` opens a local page where you test a curb change without
editing files or running simulations by hand.

```
.venv/bin/pip install -e '.[app]' eclipse-sumo
.venv/bin/python scripts/app.py        # opens http://127.0.0.1:8321
```

1. Choose 5 Av or Madison Av, and click the blocks where trucks could stop
   (blocks with a bus stop are not available).
2. Fill in the sentence: deliveries an hour, minutes each, time of day, and
   traffic.
3. Run the test. You get a verdict, the delivery level where buses become
   unreliable, a replay of the street three ways (today, trucks in the curb
   lane, trucks on side streets), where buses lose time, and what the model
   cannot tell you.

A quick test (4 seeds) takes under a minute on an 11-core laptop and a full
test (12 seeds) a few minutes. The side-street alternative gets the same
number of delivery spots as the proposal, and results show how many
deliveries actually got a spot. Limits come with a likely range, found by
resampling the seeds; it covers random variation in the simulation, not
errors in the model. If more than 5% of bus trips do not finish,
buses count as unreliable. Finished tests are saved in `results/app/`; delete
a folder there to remove a test. The server answers only on this computer. It
needs the corridor networks and calibration results (see Reproducing).

## Running the demo

`scripts/demo.py` shows the hypothetical curb-lane-to-loading proposal on
southbound 5 Av (E 72 to E 61 St) as three runs: before (bus lane as
today), after (loading in the curb lane on 6 blocks), and fix (the same
deliveries on cross streets). All three use heavy traffic (3.33x the
calibrated level), 36 deliveries per hour, and seed 0.

```
.venv/bin/pip install -e '.[demo]' eclipse-sumo
.venv/bin/python scripts/demo.py --video results/demo.mp4     # 30 s side-by-side video
.venv/bin/python scripts/demo.py --still 1800 results/demo.png # one frame, for checking
.venv/bin/python scripts/demo.py --gui                         # three live sumo-gui windows
```

- `--video` runs the three simulations headless and renders a 1920x1080
  video. The header states the finding and has a legend and a simulated
  clock. Each run is a schematic strip map of the stretch: the avenue is
  drawn 2x wider than true scale so lanes stay readable, and loading sites
  are outlined. The running average bus time sits beside the strip map, with
  its difference from before. Underneath is the stress-test chart (from
  `results/stress_m2_m4_5av_sb_curb_lane_to_loading_example.json`). The
  bus counters in each panel come from one seed; the chart is the average
  over the stress test's 12 seeds. Colours are blue for buses, orange for
  deliveries and aqua for the fix, a set chosen to stay distinguishable
  with colour blindness. Needs ffmpeg on PATH and the cairo
  library (for example `brew install cairo`). About 15 s on a laptop.
- `--gui` opens one sumo-gui window per run, stacked and zoomed to the
  stretch with north on the left; press play in each. Vehicles use the same
  colours as the video. The default window size (1500x310) fits three
  windows on a 1512x949 screen, so vehicles are small: drag a window larger
  or scroll to zoom. On macOS, sumo-gui from the eclipse-sumo package needs
  XQuartz (`brew install --cask xquartz`) running (`open -a XQuartz`). If
  `DISPLAY` is unset, the script finds the XQuartz display itself. If
  XQuartz answers "Authorization required", run
  `DISPLAY=:N xhost +si:localuser:$USER` once. `--snapshot-at T` saves
  each window's view at time T to `results/demo/<run>/snapshot.png` and
  closes it.
- Options: `--traffic-factor`, `--level`, `--seed`, `--proposal`,
  `--t0`/`--t1`/`--step` (video time range), `--out-dir` (run files,
  default `results/demo/`).

## Reproducing

```
.venv/bin/pip install -e '.[dev]' eclipse-sumo

# data (raw downloads go to data/raw/, gitignored)
.venv/bin/python scripts/fetch_ace_data.py --all-timepoints
.venv/bin/python scripts/build_ace_dataset.py            # data/ace_m2_m4/

# midtown networks and runs
.venv/bin/python scripts/sumo/build_segments.py         # data/sumo/<corridor_id>/
scripts/run_m2_m4_segments.sh M2_M4_5AV_SB M2_M4_MADISON_NB

# full routes
.venv/bin/python scripts/full_routes/build_full_routes.py segments
.venv/bin/python scripts/full_routes/build_full_routes.py network
.venv/bin/python scripts/full_routes/build_full_routes.py data
scripts/run_full_routes.sh
.venv/bin/python scripts/full_routes/aggregate_full_routes.py

# stress test (example proposal)
.venv/bin/python scripts/stress_test.py config/proposals/m2_m4_5av_sb_loading_zone_example.json
```

Compute: about 30 minutes per midtown segment and about 5 minutes per
full-route segment with 10 parallel workers on an 11-core laptop.

## Layout

```
src/citylab/        Python package (adapters, data, calibration, evaluation, sensitivity, stress)
tests/              pytest suite
tests/fixtures/     synthetic test inputs and the M2/M4 corridor template
config/             segment definitions and stress-test proposals
data/ace_m2_m4*/    aggregated M2/M4 data (real data, sources in each row)
data/sumo/          corridor specs, bus-lane patches, network checks (networks are rebuilt, not committed)
docs/               decisions, data sources, schema, network build, results
scripts/            fetch, build, run, aggregate, stress test, demo
results/            run outputs
```

## Development

```
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
```

## Dependencies

Runtime: none beyond the Python standard library (Python 3.10+).

Development:

- `pytest`: test runner.

Optional development tool (not a runtime dependency):

- SUMO (Eclipse SUMO), the first microsimulator backend. Install with
  `.venv/bin/pip install eclipse-sumo`. `citylab.sumo_env` locates the
  binaries and `SUMO_HOME` from the pip package; to export it for shell
  tools, run `export SUMO_HOME="$(.venv/bin/python -m citylab.sumo_env)"`.
  Unit tests do not need SUMO; tests that run real SUMO are skipped when
  it is not installed. See [docs/sumo_network_build.md](docs/sumo_network_build.md).

## Running the ACE rediscovery test

```
.venv/bin/python scripts/run_ace_rediscovery.py \
    --data-dir data/ace_m2_m4 --corridor M2_M4_5AV_SB \
    --param "bus_dwell_s@peak=50,60,70" --param "background_scale=0.3,0.6" \
    --obstruction-option fit_pre --pre-obstruction 0,1,2,4 --seeds 2 --workers 10 \
    --sweep-reference-file data/ace_m2_m4/warning_period_rates_M2_M4_5AV_SB.csv \
    --sweep-reference-label "warning-period rate (provisional)"
```

`--obstruction-option` chooses how the pre-period obstruction input is
obtained: `fit_pre` (default, Option C) fits it from `--pre-obstruction`
candidates; `observed` reads it from `scenario_inputs.csv`.
`--sweep-reference-file` adds the Option D sweep. `name@period` parameters
apply to one time period only. Input files: [docs/data_schema.md](docs/data_schema.md).

### How the test works

1. **Load** (`citylab.data`): corridor, route-level speeds, and per-month
   scenario inputs. Months are classified as pre, transition (camera
   warning period), or post.
2. **Calibrate** (`citylab.calibration.calibrate`): grid search; each
   combination is simulated for every pre-enforcement (month, time period)
   and scored by RMSE against observed speed. Post-enforcement speeds are
   not read. Repeated runs are cached and runs can be parallel.
3. **Predict** (`citylab.calibration.predict`): rerun the best parameters
   with post-enforcement inputs (camera-measured obstruction, headway,
   ridership, traffic).
4. **Evaluate** (`citylab.evaluation`): compare `predicted post - simulated
   pre` with `observed post - observed pre`, per period and overall.

## Status

Implemented and tested:

- Simulator adapter interface; SUMO adapter with input generation (bus
  services, weighted obstruction sites with observed duration classes,
  general and cross-street traffic, coordinated signals, proposed curb
  changes), tripinfo parsing with per-trip results, and optional
  diagnostics. Unit tests run without SUMO; integration tests run SUMO when
  installed.
- Loader with schema validation and bus-hour weighting; calibration with
  per-period parameters, caching, and parallel runs; evaluation; Option C
  and Option D; CLI.
- M2/M4 data pipeline from data.ny.gov, NYC Open Data, MTA GTFS, and OSM;
  network build with documented NYC DOT bus-lane patches.
- Stress testing of proposed curb changes.

Known limitations are listed in each results document and in
[docs/decisions.md](docs/decisions.md). The most important: traffic counts
are old or proxied, signal timings are assumed, the pre-camera obstruction
rate is not observed, and seasonal effects other than ridership are not
modeled.
