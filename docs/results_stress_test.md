# Stress test of proposed curb changes (second milestone)

**Both proposals below are hypothetical examples written to exercise the
method. Neither is a real NYC DOT or MTA proposal.**

Code: `citylab.stress`, `scripts/stress_test.py`. Proposals:
`config/proposals/`. Results: `results/stress_*.json`. Run 2026-12-21.

## Method

1. **Corridor:** southbound 5 Av (M2_M4_5AV_SB) with the parameters
   calibrated in the ACE rediscovery test (peak: dwell 60 s,
   `background_scale` 0.3), and the observed inputs of October 2025, peak
   (headway, dwell index, camera-measured obstruction 1.33/h with the
   observed duration classes, traffic counts).
2. **Change:** vehicles standing in the curb lane at the proposed sites for
   600 s each (an assumption), arriving at a swept rate (arrivals per hour,
   all sites together).
3. **Traffic levels:** factors 1, 2, and 3.33 on the calibrated
   `background_scale`. Factor 3.33 puts general traffic at the NYC DOT
   counted volume (about 1,100 vehicles per hour on 5 Av); the calibration
   fit 0.3 and 0.9 almost equally well, so the traffic level is uncertain.
4. **Reliability criterion:** reliability breaks when mean bus speed falls
   more than 10% or the 90th percentile of bus travel time per mile rises
   more than 20% against the no-change baseline at the same traffic level.
   The threshold is interpolated between the last passing and first failing
   level.
5. **Noise control:** 12 seeds per level, trips pooled. Obstruction and
   loading vehicles are drawn by CityLab from separate random streams per
   seed (common random numbers), so each seed has the same ACE obstruction
   events at every level. Without this, one rare long blockage in the
   baseline produced a spurious 0.25 mph difference.
6. **Explanation:** from SUMO diagnostics (edge data for buses and all
   traffic, bus lane changes), as numbers and template sentences. No
   language model is involved.
7. **Fix:** the same deliveries moved to cross streets, rerun with the same
   levels, traffic, and seeds.

## Proposal 1: one loading zone, 5 Av between E 65 and E 64 St

Wall time: 420.7 s (4 workers).

| traffic factor | arrivals/h | change: mean mph (se) | change: p90 s/mile | change: buffer | change: bus lane changes/trip | fix: mean mph (se) | fix: p90 s/mile |
|---------------:|-----------:|----------------------:|-------------------:|---------------:|------------------------------:|-------------------:|----------------:|
| 1 | 0 | 5.42 (0.04) | 787 | 0.32 | 11.32 | 5.42 (0.04) | 787 |
| 1 | 2 | 5.43 (0.04) | 786 | 0.32 | 11.98 | 5.43 (0.04) | 786 |
| 1 | 4 | 5.43 (0.05) | 786 | 0.32 | 12.42 | 5.42 (0.04) | 786 |
| 1 | 8 | 5.45 (0.05) | 793 | 0.32 | 13.11 | 5.44 (0.04) | 786 |
| 1 | 12 | 5.46 (0.05) | 787 | 0.33 | 13.28 | 5.43 (0.04) | 786 |
| 1 | 16 | 5.45 (0.05) | 786 | 0.32 | 13.34 | 5.44 (0.04) | 786 |
| 1 | 24 | 5.47 (0.05) | 786 | 0.33 | 13.41 | 5.43 (0.05) | 787 |
| 1 | 36 | 5.46 (0.05) | 787 | 0.33 | 13.40 | 5.43 (0.04) | 786 |
| 1 | 48 | 5.46 (0.05) | 786 | 0.33 | 13.42 | 5.43 (0.04) | 788 |
| 2 | 0 | 5.40 (0.05) | 831 | 0.31 | 11.36 | 5.40 (0.05) | 831 |
| 2 | 2 | 5.41 (0.04) | 791 | 0.31 | 12.01 | 5.40 (0.05) | 791 |
| 2 | 4 | 5.42 (0.04) | 786 | 0.32 | 12.41 | 5.41 (0.05) | 787 |
| 2 | 8 | 5.41 (0.04) | 801 | 0.31 | 13.14 | 5.42 (0.04) | 792 |
| 2 | 12 | 5.41 (0.04) | 818 | 0.32 | 13.27 | 5.40 (0.04) | 800 |
| 2 | 16 | 5.40 (0.04) | 801 | 0.31 | 13.36 | 5.40 (0.04) | 787 |
| 2 | 24 | 5.40 (0.04) | 820 | 0.31 | 13.37 | 5.41 (0.04) | 786 |
| 2 | 36 | 5.42 (0.05) | 789 | 0.32 | 13.43 | 5.41 (0.05) | 786 |
| 2 | 48 | 5.43 (0.04) | 818 | 0.32 | 13.42 | 5.41 (0.04) | 786 |
| 3.33 | 0 | 5.31 (0.05) | 788 | 0.29 | 11.89 | 5.31 (0.05) | 788 |
| 3.33 | 2 | 5.24 (0.05) | 848 | 0.27 | 12.65 | 5.30 (0.05) | 788 |
| 3.33 | 4 | 5.22 (0.05) | 845 | 0.27 | 12.99 | 5.32 (0.04) | 786 |
| 3.33 | 8 | 5.13 (0.04) | 848 | 0.33 | 13.45 | 5.31 (0.04) | 786 |
| 3.33 | 12 | 5.16 (0.03) | 848 | 0.26 | 13.49 | 5.31 (0.05) | 800 |
| 3.33 | 16 | 5.16 (0.04) | 848 | 0.26 | 13.61 | 5.29 (0.04) | 818 |
| 3.33 | 24 | 5.17 (0.04) | 845 | 0.26 | 13.58 | 5.32 (0.04) | 793 |
| 3.33 | 36 | 5.19 (0.03) | 848 | 0.26 | 13.59 | 5.31 (0.05) | 789 |
| 3.33 | 48 | 5.18 (0.03) | 845 | 0.26 | 13.59 | 5.32 (0.05) | 790 |

| traffic factor | threshold without fix (arrivals/h) | threshold with fix | max tested |
|---------------:|-----------------------------------:|-------------------:|-----------:|
| 1 | no break | no break | 48 |
| 2 | no break | no break | 48 |
| 3.33 | no break | no break | 48 |

**Change:** Bus reliability did not break for 'Curbside loading zone, 5 Av between E 65 and E 64 St (hypothetical)' up to 48 arrivals/hour at traffic factor 1; the chain below is for that highest level.
- At 48 arrivals/hour, vehicles at 'Curbside loading zone, 5 Av between E 65 and E 64 St (hypothetical)' stand in the curb lane for 600 s each, so each site is occupied about 100% of the time.
- Buses change lanes 13.4 times per trip, against 11.3 without the change.
- General-traffic occupancy on the site block(s) changes by +3.2 percentage points on average, and general-traffic speed there by -15.0 mph.
- Upstream of the first site, the largest general-traffic occupancy rise is +0.0 points (route block 6 of 33 (2 block(s) before the first site block)); a large rise there would mean the queue spills back past the sites.
- Buses lose 3 s more per trip in total; 5% of it on the site blocks. The largest increases: route block 9 of 33 (1 block(s) after a site block) (+1 s per trip); route block 13 of 33 (5 block(s) after a site block) (+1 s per trip); route block 11 of 33 (3 block(s) after a site block) (+1 s per trip) (69% of the added delay).
- Mean bus speed changes +0.7% and 90th percentile travel time per mile -0.1% against the baseline.

**Change:** Bus reliability did not break for 'Curbside loading zone, 5 Av between E 65 and E 64 St (hypothetical)' up to 48 arrivals/hour at traffic factor 2; the chain below is for that highest level.
- At 48 arrivals/hour, vehicles at 'Curbside loading zone, 5 Av between E 65 and E 64 St (hypothetical)' stand in the curb lane for 600 s each, so each site is occupied about 100% of the time.
- Buses change lanes 13.4 times per trip, against 11.4 without the change.
- General-traffic occupancy on the site block(s) changes by +3.2 percentage points on average, and general-traffic speed there by -11.1 mph.
- Upstream of the first site, the largest general-traffic occupancy rise is +0.0 points (route block 1 of 33 (7 block(s) before the first site block)); a large rise there would mean the queue spills back past the sites.
- Buses lose 4 s more per trip in total; 11% of it on the site blocks. The largest increases: route block 11 of 33 (3 block(s) after a site block) (+1 s per trip); route block 24 of 33 (16 block(s) after a site block) (+1 s per trip); route block 13 of 33 (5 block(s) after a site block) (+1 s per trip) (60% of the added delay).
- Mean bus speed changes +0.6% and 90th percentile travel time per mile -1.6% against the baseline.

**Change:** Bus reliability did not break for 'Curbside loading zone, 5 Av between E 65 and E 64 St (hypothetical)' up to 48 arrivals/hour at traffic factor 3.33; the chain below is for that highest level.
- At 48 arrivals/hour, vehicles at 'Curbside loading zone, 5 Av between E 65 and E 64 St (hypothetical)' stand in the curb lane for 600 s each, so each site is occupied about 100% of the time.
- Buses change lanes 13.6 times per trip, against 11.9 without the change.
- General-traffic occupancy on the site block(s) changes by +3.4 percentage points on average, and general-traffic speed there by -0.4 mph.
- Upstream of the first site, the largest general-traffic occupancy rise is +0.1 points (route block 7 of 33 (1 block(s) before the first site block)); a large rise there would mean the queue spills back past the sites.
- Buses lose 47 s more per trip in total; 59% of it on the site blocks. The largest increases: route block 8 of 33 (a site block) (+28 s per trip); route block 9 of 33 (1 block(s) after a site block) (+13 s per trip); route block 12 of 33 (4 block(s) after a site block) (+2 s per trip) (91% of the added delay).
- Mean bus speed changes -2.5% and 90th percentile travel time per mile +7.2% against the baseline.

**Fix:** Bus reliability did not break for 'Same loading zone moved to E 64 St just east of 5 Av (hypothetical)' up to 48 arrivals/hour at traffic factor 1; the chain below is for that highest level.
- At 48 arrivals/hour, vehicles at 'Same loading zone moved to E 64 St just east of 5 Av (hypothetical)' stand in the curb lane for 600 s each, so each site is occupied about 100% of the time.
- Buses change lanes 11.3 times per trip, against 11.3 without the change.
- Buses lose 1 s more per trip in total; 0% of it on the site blocks. The largest increases: route block 29 of 33 (+0 s per trip); route block 20 of 33 (+0 s per trip); route block 18 of 33 (+0 s per trip) (60% of the added delay).
- Mean bus speed changes +0.1% and 90th percentile travel time per mile +0.1% against the baseline.

**Fix:** Bus reliability did not break for 'Same loading zone moved to E 64 St just east of 5 Av (hypothetical)' up to 48 arrivals/hour at traffic factor 2; the chain below is for that highest level.
- At 48 arrivals/hour, vehicles at 'Same loading zone moved to E 64 St just east of 5 Av (hypothetical)' stand in the curb lane for 600 s each, so each site is occupied about 100% of the time.
- Buses change lanes 11.3 times per trip, against 11.4 without the change.
- Buses lose 2 s more per trip in total; 0% of it on the site blocks. The largest increases: route block 27 of 33 (+1 s per trip); route block 3 of 33 (+1 s per trip); route block 30 of 33 (+0 s per trip) (85% of the added delay).
- Mean bus speed changes +0.1% and 90th percentile travel time per mile -5.4% against the baseline.

**Fix:** Bus reliability did not break for 'Same loading zone moved to E 64 St just east of 5 Av (hypothetical)' up to 48 arrivals/hour at traffic factor 3.33; the chain below is for that highest level.
- At 48 arrivals/hour, vehicles at 'Same loading zone moved to E 64 St just east of 5 Av (hypothetical)' stand in the curb lane for 600 s each, so each site is occupied about 100% of the time.
- Buses change lanes 11.8 times per trip, against 11.9 without the change.
- Buses lose 5 s more per trip in total; 0% of it on the site blocks. The largest increases: route block 18 of 33 (+1 s per trip); route block 24 of 33 (+1 s per trip); route block 14 of 33 (+1 s per trip) (53% of the added delay).
- Mean bus speed changes +0.0% and 90th percentile travel time per mile +0.2% against the baseline.

## Proposal 2: curb bus lane between E 72 and E 61 St converted to loading

Loading mid-block on the 6 blocks of that section without a bus stop. The
fix moves the same deliveries onto E 64 St and E 70 St, 20 m east of 5 Av
(the cross streets leaving 5 Av eastward in that section; Central Park
transverse roads excluded). Wall time: 413.9 s (4 workers).

| traffic factor | arrivals/h | change: mean mph (se) | change: p90 s/mile | change: buffer | change: bus lane changes/trip | fix: mean mph (se) | fix: p90 s/mile |
|---------------:|-----------:|----------------------:|-------------------:|---------------:|------------------------------:|-------------------:|----------------:|
| 1 | 0 | 5.42 (0.04) | 787 | 0.32 | 11.32 | 5.42 (0.04) | 787 |
| 1 | 6 | 5.44 (0.05) | 786 | 0.32 | 12.74 | 5.43 (0.04) | 787 |
| 1 | 12 | 5.44 (0.04) | 788 | 0.32 | 14.29 | 5.43 (0.04) | 787 |
| 1 | 24 | 5.45 (0.05) | 800 | 0.32 | 15.68 | 5.43 (0.04) | 786 |
| 1 | 36 | 5.43 (0.04) | 787 | 0.32 | 16.61 | 5.43 (0.04) | 786 |
| 1 | 48 | 5.45 (0.05) | 802 | 0.32 | 16.87 | 5.43 (0.04) | 786 |
| 1 | 72 | 5.43 (0.04) | 799 | 0.32 | 16.94 | 5.43 (0.04) | 787 |
| 1 | 96 | 5.43 (0.05) | 799 | 0.32 | 17.23 | 5.43 (0.04) | 786 |
| 1 | 144 | 5.44 (0.05) | 817 | 0.32 | 17.18 | 5.43 (0.04) | 786 |
| 2 | 0 | 5.40 (0.05) | 831 | 0.31 | 11.36 | 5.40 (0.05) | 831 |
| 2 | 6 | 5.40 (0.04) | 786 | 0.31 | 12.78 | 5.40 (0.05) | 786 |
| 2 | 12 | 5.40 (0.04) | 801 | 0.31 | 14.33 | 5.41 (0.05) | 786 |
| 2 | 24 | 5.41 (0.05) | 799 | 0.31 | 15.83 | 5.40 (0.04) | 787 |
| 2 | 36 | 5.39 (0.04) | 817 | 0.31 | 16.78 | 5.41 (0.04) | 792 |
| 2 | 48 | 5.38 (0.04) | 801 | 0.31 | 17.02 | 5.40 (0.04) | 824 |
| 2 | 72 | 5.39 (0.04) | 793 | 0.31 | 17.24 | 5.40 (0.04) | 786 |
| 2 | 96 | 5.40 (0.04) | 801 | 0.31 | 17.46 | 5.42 (0.04) | 786 |
| 2 | 144 | 5.40 (0.05) | 819 | 0.31 | 17.32 | 5.41 (0.04) | 786 |
| 3.33 | 0 | 5.31 (0.05) | 788 | 0.29 | 11.89 | 5.31 (0.05) | 788 |
| 3.33 | 6 | 5.17 (0.06) | 874 | 0.26 | 13.18 | 5.31 (0.05) | 786 |
| 3.33 | 12 | 5.00 (0.05) | 903 | 0.27 | 14.92 | 5.32 (0.04) | 790 |
| 3.33 | 24 | 4.78 (0.06) | 954 | 0.29 | 16.99 | 5.29 (0.04) | 828 |
| 3.33 | 36 | 4.64 (0.04) | 963 | 0.32 | 18.53 | 5.31 (0.05) | 786 |
| 3.33 | 48 | 4.55 (0.03) | 1013 | 0.30 | 19.53 | 5.32 (0.05) | 801 |
| 3.33 | 72 | 4.45 (0.03) | 1015 | 0.28 | 19.91 | 5.30 (0.04) | 828 |
| 3.33 | 96 | 4.49 (0.03) | 1013 | 0.27 | 20.36 | 5.30 (0.04) | 788 |
| 3.33 | 144 | 4.48 (0.04) | 1014 | 0.29 | 20.20 | 5.31 (0.05) | 823 |

| traffic factor | threshold without fix (arrivals/h) | threshold with fix | max tested |
|---------------:|-----------------------------------:|-------------------:|-----------:|
| 1 | no break | no break | 144 |
| 2 | no break | no break | 144 |
| 3.33 | 22.0 | no break | 144 |

**Change:** Bus reliability did not break for 'Curb bus lane between E 72 and E 61 St converted to loading, 7 AM to 7 PM (hypothetical)' up to 144 arrivals/hour at traffic factor 1; the chain below is for that highest level.
- At 144 arrivals/hour, vehicles at 'Curb bus lane between E 72 and E 61 St converted to loading, 7 AM to 7 PM (hypothetical)' stand in the curb lane for 600 s each, so each site is occupied about 100% of the time.
- Buses change lanes 17.2 times per trip, against 11.3 without the change.
- General-traffic occupancy on the site block(s) changes by +3.1 percentage points on average, and general-traffic speed there by -14.4 mph.
- Upstream of the first site, the largest general-traffic occupancy rise is +0.0 points (route block 1 of 33 (1 block(s) before the first site block)); a large rise there would mean the queue spills back past the sites.
- Buses lose 6 s more per trip in total; 49% of it on the site blocks. The largest increases: route block 3 of 33 (a site block) (+1 s per trip); route block 24 of 33 (15 block(s) after a site block) (+1 s per trip); route block 13 of 33 (4 block(s) after a site block) (+1 s per trip) (52% of the added delay).
- Mean bus speed changes +0.3% and 90th percentile travel time per mile +3.9% against the baseline.

**Change:** Bus reliability did not break for 'Curb bus lane between E 72 and E 61 St converted to loading, 7 AM to 7 PM (hypothetical)' up to 144 arrivals/hour at traffic factor 2; the chain below is for that highest level.
- At 144 arrivals/hour, vehicles at 'Curb bus lane between E 72 and E 61 St converted to loading, 7 AM to 7 PM (hypothetical)' stand in the curb lane for 600 s each, so each site is occupied about 100% of the time.
- Buses change lanes 17.3 times per trip, against 11.4 without the change.
- General-traffic occupancy on the site block(s) changes by +3.1 percentage points on average, and general-traffic speed there by -10.5 mph.
- Upstream of the first site, the largest general-traffic occupancy rise is +0.1 points (route block 1 of 33 (1 block(s) before the first site block)); a large rise there would mean the queue spills back past the sites.
- Buses lose 7 s more per trip in total; 78% of it on the site blocks. The largest increases: route block 3 of 33 (a site block) (+2 s per trip); route block 9 of 33 (a site block) (+1 s per trip); route block 8 of 33 (a site block) (+1 s per trip) (57% of the added delay).
- Mean bus speed changes +0.1% and 90th percentile travel time per mile -1.4% against the baseline.

**Change:** Bus reliability breaks at about 22.0 arrivals/hour at 'Curb bus lane between E 72 and E 61 St converted to loading, 7 AM to 7 PM (hypothetical)' (traffic factor 3.33).
- At 24 arrivals/hour, vehicles at 'Curb bus lane between E 72 and E 61 St converted to loading, 7 AM to 7 PM (hypothetical)' stand in the curb lane for 600 s each, so each site is occupied about 67% of the time.
- Buses change lanes 17.0 times per trip, against 11.9 without the change.
- General-traffic occupancy on the site block(s) changes by +1.5 percentage points on average, and general-traffic speed there by -0.1 mph.
- Upstream of the first site, the largest general-traffic occupancy rise is +0.1 points (route block 1 of 33 (1 block(s) before the first site block)); a large rise there would mean the queue spills back past the sites.
- Buses lose 138 s more per trip in total; 90% of it on the site blocks. The largest increases: route block 5 of 33 (a site block) (+28 s per trip); route block 3 of 33 (a site block) (+27 s per trip); route block 9 of 33 (a site block) (+27 s per trip) (59% of the added delay).
- Mean bus speed changes -10.0% and 90th percentile travel time per mile +21.1% against the baseline.
- Result: 90th percentile travel time per mile 21.1% above baseline (limit 20%).

**Fix:** Bus reliability did not break for 'The same loading moved to the adjoining cross streets (2 sites) (hypothetical)' up to 144 arrivals/hour at traffic factor 1; the chain below is for that highest level.
- At 144 arrivals/hour, vehicles at 'The same loading moved to the adjoining cross streets (2 sites) (hypothetical)' stand in the curb lane for 600 s each, so each site is occupied about 100% of the time.
- Buses change lanes 11.3 times per trip, against 11.3 without the change.
- Buses lose 2 s more per trip in total; 0% of it on the site blocks. The largest increases: route block 20 of 33 (+1 s per trip); route block 29 of 33 (+0 s per trip); route block 30 of 33 (+0 s per trip) (64% of the added delay).
- Mean bus speed changes +0.1% and 90th percentile travel time per mile -0.1% against the baseline.

**Fix:** Bus reliability did not break for 'The same loading moved to the adjoining cross streets (2 sites) (hypothetical)' up to 144 arrivals/hour at traffic factor 2; the chain below is for that highest level.
- At 144 arrivals/hour, vehicles at 'The same loading moved to the adjoining cross streets (2 sites) (hypothetical)' stand in the curb lane for 600 s each, so each site is occupied about 100% of the time.
- Buses change lanes 11.4 times per trip, against 11.4 without the change.
- Buses lose 2 s more per trip in total; 0% of it on the site blocks. The largest increases: route block 27 of 33 (+1 s per trip); route block 3 of 33 (+1 s per trip); route block 7 of 33 (+0 s per trip) (80% of the added delay).
- Mean bus speed changes +0.1% and 90th percentile travel time per mile -5.4% against the baseline.

**Fix:** Bus reliability did not break for 'The same loading moved to the adjoining cross streets (2 sites) (hypothetical)' up to 144 arrivals/hour at traffic factor 3.33; the chain below is for that highest level.
- At 144 arrivals/hour, vehicles at 'The same loading moved to the adjoining cross streets (2 sites) (hypothetical)' stand in the curb lane for 600 s each, so each site is occupied about 100% of the time.
- Buses change lanes 12.0 times per trip, against 11.9 without the change.
- Buses lose 9 s more per trip in total; 0% of it on the site blocks. The largest increases: route block 25 of 33 (+3 s per trip); route block 20 of 33 (+1 s per trip); route block 33 of 33 (+1 s per trip) (59% of the added delay).
- Mean bus speed changes -0.1% and 90th percentile travel time per mile +4.5% against the baseline.

## Findings

- **Conditions under which reliability breaks.** At the calibrated traffic
  level and at twice it, neither proposal breaks reliability at any tested
  use level: buses change lanes more often (about 11 to 17 times per trip)
  but the adjacent general lanes are light enough that passing costs
  almost nothing. At the counted traffic level (factor 3.33), proposal 2
  breaks reliability at about **22 arrivals per hour** (90th percentile
  time per mile +21.1%, mean speed -10.0% at 24 per hour). Proposal 1 never
  breaks: its effect stops growing at about 8 arrivals per hour, when the
  one curb block is occupied all the time, and the worst case is -2.5% mean
  speed and +7.2% p90.
- **Causal chain.** A vehicle standing in the curb lane forces buses into a
  general lane. With traffic at the counted level, each merge costs about
  27 to 28 s per trip per blocked block; 90% of the added delay in
  proposal 2 is on the site blocks themselves. General-traffic occupancy
  rises only 1.5 to 3.4 points on those blocks and not at all upstream, so
  the queue does not spill back to the previous signal. The delay adds up
  block by block, which is why one block cannot break reliability and six
  can.
- **Fix.** Moving the deliveries to the cross streets removes the effect
  within noise at every level tested (no break up to 144 arrivals per
  hour), because the buses never meet them. The model does not represent
  the cost of the cross-street sites to cross traffic or turning vehicles
  beyond what the cross-street flows show.

## Limitations

- **The proposal 2 fix has less room than the change.** It has 2 spots
  against 6, and a spot holds one vehicle for 600 s, so it can take at most
  12 deliveries per hour. In the demo run (36 per hour, seed 0), 26
  deliveries got a spot in the curb lane within the hour and 12 on the side
  streets. Later arrivals wait outside the network and delay nobody, so "no
  break up to 144" does not show that the side streets can absorb that many
  deliveries. Runs made after this note report `deliveries_served_per_h`, and
  the web app gives the alternative as many spots as the proposal.
- The calibrated traffic level is uncertain, and the answer depends on it:
  the break appears only at the counted volume.
- Loading dwell (600 s) is assumed; the ACE sightings suggest long
  obstructions are common (median gap about 700 s).
- Right turns across the curb lane, pedestrians, double parking beyond the
  ACE input, and signal timing are simplified (see decisions.md).
- One base scenario (October 2025, peak). Other months and off-peak are not
  tested here; the method supports them by changing `base` in the proposal.
