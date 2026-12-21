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

### M2/M4 run

The rediscovery test has been run on M2/M4 (southbound 5 Av, 72 St to
41/42 St). Results: [docs/results_ace_m2_m4.md](docs/results_ace_m2_m4.md).
Every modeling and data decision: [docs/decisions.md](docs/decisions.md).
To reproduce:

```
.venv/bin/pip install eclipse-sumo
.venv/bin/python scripts/fetch_ace_data.py
.venv/bin/python scripts/build_ace_dataset.py
scripts/sumo/build_m2_m4.sh
.venv/bin/python scripts/run_ace_rediscovery.py --data-dir data/ace_m2_m4 \
  --corridor M2_M4_5AV_MADISON \
  --param "bus_dwell_s@peak=50,60,70,80,90,100" --param "bus_dwell_s@off_peak=50,60,70,80,90,100" \
  --param "blockage_duration_s=300,600" --param "background_scale=0.5,0.85" \
  --obstruction-option fit_pre --pre-obstruction 0.5,1,2,4,8,16 --seeds 3 --workers 10 \
  --sweep-reference-file data/ace_m2_m4/warning_period_rates.csv \
  --sweep-reference-label "warning-period violation rate (provisional choice)"
```

## Status

See the "Status" section at the end of this file for what is implemented,
what is stubbed, and what data is still needed.

## Layout

```
src/citylab/        Python package
tests/              pytest suite
tests/fixtures/     small synthetic test inputs (not real data)
docs/               schema and design notes
scripts/            command-line entry points
results/            evaluation output (not committed)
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
    --data-dir path/to/corridor_data \
    --corridor <corridor_id> \
    --param <name>=<v1>,<v2>,... \
    --param <name>=<v1>,<v2>,... \
    --pre-obstruction <v1>,<v2>,... \
    --seeds 3
```

`--obstruction-option` chooses how the pre-period obstruction input is
obtained: `fit_pre` (default) fits it from `--pre-obstruction` candidates;
`observed` reads it from `scenario_inputs.csv`. The sensitivity sweep over
an assumed pre rate is a library function,
`citylab.sensitivity.obstruction_sensitivity`, with no CLI flag yet.

Input files are described in [docs/data_schema.md](docs/data_schema.md).
Results are written to `results/ace_rediscovery_<corridor_id>.json` (or
`--out`) and a summary table is printed. The script needs a working SUMO
backend; until the corridor SUMO model exists it exits with an error.

### How the test works

1. **Load** (`citylab.data`): read the corridor, route-level bus speeds,
   and per-month scenario inputs. Months are classified as pre, transition
   (camera warning period), or post relative to the corridor's dates.
2. **Calibrate** (`citylab.calibration.calibrate`): grid search over the
   given parameter candidates. Each combination is simulated for every
   pre-enforcement (month, time period) and scored by RMSE against observed
   corridor speed. Post-enforcement speeds are not read. Under the default
   `fit_pre` option the pre-period obstruction rate (one per time period)
   is part of the grid.
3. **Predict** (`citylab.calibration.predict`): rerun the best parameters
   with post-enforcement scenario inputs.
4. **Evaluate** (`citylab.evaluation`): per time period and overall,
   compare `predicted post - simulated pre` with `observed post - observed
   pre`, in mph and percent, and report the error.

## Status

Implemented and tested (without SUMO):

- `SimulatorAdapter` interface and contract tests.
- `SumoAdapter`: SUMO input generation, command construction, subprocess
  invocation, and tripinfo parsing (distance-weighted bus speed).
- CSV loader with schema validation.
- Grid-search calibration, post-period prediction, change comparison,
  JSON results output, and the command-line script.
- Pre-period obstruction options: `fit_pre` (Option C, default) and
  `observed`, plus a sensitivity sweep at 0.5x, 1x and 2x of a
  caller-supplied reference rate (Option D).

Stubbed / TODO:

- `SumoAdapter._prepare_inputs` writes a `.sumocfg`, a bus route file
  (dwell as stop durations), and an additional file (bus stops and
  bus-lane obstruction flows) from a JSON corridor spec. The generated
  files have not been run through SUMO yet.
- Camera violation counts are passed to the simulator unscaled as
  obstruction events per hour. Whether and how to convert them is an open
  decision (TODO in `citylab/calibration.py`).
- The sensitivity sweep's reference rate has no agreed source (TODO).
- Calibration is a plain grid search. A finer search may be needed once
  real simulator runs and their cost are known.

Data still needed (none is in this repository; see
[docs/data_schema.md](docs/data_schema.md#data-still-needed-todo)):

- Confirmation of the M2/M4 corridor and its dates, and the citation URLs
  for `tests/fixtures/ace_m2_m4_template.csv`.
- Route-level monthly bus speeds before and after enforcement.
- A bus-lane obstruction measure for both periods, and a documented
  decision on how to represent the pre-camera period, since camera
  violation records only begin when cameras do.

The only data in the repository is a synthetic fixture in
`tests/fixtures/synthetic_corridor/`, generated from a test-only toy
formula. It is not a real corridor and its results mean nothing about ACE.
