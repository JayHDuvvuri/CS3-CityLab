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

### Status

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

- `pytest` — test runner.

External (not installed by pip, optional for tests):

- SUMO (Eclipse SUMO) — the first microsimulator backend. Tests do not
  require it; SUMO calls are isolated in the adapter and mocked in tests.
