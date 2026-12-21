# SYNTHETIC test fixture — not real data

Every value in this directory is invented for unit tests. The corridor,
routes, dates, violation rates, and speeds do not describe any real place
or any ACE corridor.

Speeds were generated from the test-only `FakeAdapter` formula in
`tests/fakes.py` with `free_speed_mph = 10` and `blockage_delay_s = 40`,
then offset by +0.2 / -0.2 mph for the two routes (so the route mean equals
the formula). Months 2023-04 to 2023-06 fall in the camera/warning window
and are classified as transition; they have speeds but no scenario inputs.
