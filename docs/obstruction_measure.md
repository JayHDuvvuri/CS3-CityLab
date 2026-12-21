# Pre-period obstruction measure

Status: **not decided.** The code supports options C and D and keeps the
choice configurable. Option A is available as an input to D (as the
reference rate). Option B is not implemented.

## The problem

The simulator needs a bus-lane obstruction rate for each period. After
cameras start, ACE violation records give a measure of obstruction. Before
cameras start there are no camera records, so the pre-period value, which
the test depends on, is not directly observed.

## Options

### A. Warning-period rate as the pre value

Use the violation rate recorded during the 60-day warning period
(2025-05-19 to 2025-07-17 for M2/M4) as the pre-period obstruction rate.

- For: real camera data, measured the same way as the post value.
- Against: drivers may already respond to cameras and warning notices, so
  the warning rate likely understates pre-camera obstruction. The size of
  that effect is unknown.

### B. Independent field count (forward only)

Count obstructions in the field (video or manual survey) before cameras
start on a future corridor.

- For: a direct measurement of the quantity the simulator needs.
- Against: impossible for M2/M4, whose pre period is over. Only usable for
  routes not yet enforced. Not implemented.

### C. Fit the pre value as a free parameter (current default)

Treat the pre-period obstruction rate as a calibration parameter (one per
time period). Post-period obstruction comes from camera data.

- For: needs no assumption about the pre-period rate.
- Against: see "identifiability" below.

Code: `ObstructionConfig(option=ObstructionOption.FIT_PRE, pre_candidates=...)`,
CLI `--obstruction-option fit_pre --pre-obstruction v1,v2,...`.

### D. Sensitivity sweep

Fix the pre-period rate at 0.5x, 1x, and 2x of a reference rate,
recalibrate the other parameters each time, and report how far the
predicted change moves.

- For: shows how much the result depends on the pre-period assumption.
- Against: needs a reference rate, which is itself an assumption. For the
  M2/M4 run the warning-period rate (option A) is used as the reference, as
  a provisional choice.

Code: `citylab.sensitivity.obstruction_sensitivity(..., reference_rate=...)`.

## Identifiability (affects C, and D's recalibration)

Bus speed alone does not separate how often the lane is blocked from how
long each blockage lasts. In the test fake model only the product of rate
and duration matters, so 30 blockages/hour of 40 s and 60/hour of 20 s fit
the pre period equally well but predict different post speeds, because the
post rate is fixed by camera data while the duration carries over. A
unit test (`test_fit_pre_cannot_separate_rate_from_duration`) shows this.

Whether SUMO separates the two is an empirical question (queueing is not
linear in rate times duration). Calibration reports every candidate within
a tie tolerance of the best fit as `near_best`, and the evaluation summary
warns when there is more than one. Fixing the blockage duration from an
independent source would remove the trade-off.

## Camera-count conversion (affects every option)

Camera violation counts are not obstruction events per hour:

- A violation is recorded only when equipped buses pass. Obstructions with
  no bus passing are not seen.
- MTA's ACE page states that a vehicle standing in a bus lane is ticketed
  only if it stays more than 5 minutes and is seen by two buses. Short
  stops, which still delay buses, are not counted. (Stated in the working
  brief; the MTA page was not retrieved here.)
- The dataset mixes three violation types (bus lane, bus stop, double
  parked) and many statuses (issued, exempt, technical issue). Which of
  these correspond to the simulator's lane blockage is a choice.

The code passes the count-based rate to the simulator unscaled. This is a
TODO in `src/citylab/calibration.py`. Under option C the pre value is fitted
in simulator units while the post value is in camera units, so any scale
mismatch goes directly into the predicted change.
