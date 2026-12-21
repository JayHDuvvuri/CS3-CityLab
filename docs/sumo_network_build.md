# Building the SUMO network for a corridor

SUMO is an optional development tool, not a runtime dependency. Install it
into the project venv:

```
.venv/bin/pip install eclipse-sumo
export SUMO_HOME="$(.venv/bin/python -m citylab.sumo_env)"
export PATH="$PWD/.venv/bin:$PATH"
```

`citylab.sumo_env` finds the binaries and `SUMO_HOME` from the pip package
when they are not set, so the adapter and tests work without the exports.

## Steps

1. **Choose a bounded test segment** and record its extent and the reason
   for choosing it (see the corridor section below).
2. **Get an OSM extract** covering the segment plus a few blocks of buffer.
   Save it under `data/raw/` (gitignored). Record the query, the bounding
   box, and the download date.
3. **Build the network:**

   ```
   scripts/sumo/build_network.sh data/raw/<corridor>.osm data/sumo/<corridor> <corridor_id>
   ```

   The script runs netconvert with:

   | option | purpose |
   |--------|---------|
   | `--geometry.remove` | merge edges split only for geometry |
   | `--junctions.join` | join clustered junctions (wide Manhattan intersections) |
   | `--ramps.guess` | guess on/off ramps |
   | `--tls.guess-signals true` | infer signals from OSM signal nodes |
   | `--tls.discard-simple` | drop guessed signals that are not at real intersections |
   | `--tls.join` | join signals at clustered junctions |
   | `--no-turnarounds true` | no U-turns |
   | `--no-warnings` | quieter log |
   | `--output.street-names true` | keep OSM street names on edges, needed for the network checks |

   `--remove-edges.isolated` is not used. In an earlier test it deleted
   every edge of a small linear network. It should only be added after
   showing on the real network that it does not remove corridor edges.

   Extra arguments after the corridor id are passed to netconvert, which is
   how documented patches (for example `--edge-files` adding a missing bus
   lane) are applied.

4. **Check the network** (record results below):
   - edge count;
   - bus lanes exist where NYC DOT says they do (lanes with
     `allow="bus"` or similar on the corridor edges);
   - the list of signals netconvert guessed on the corridor.
5. **Write the corridor spec JSON** (`docs/data_schema.md`, "SUMO corridor
   spec"): bus route edges, stops, blockage sites, headway.

## Corridor network checks

Results are added here per corridor as they are run.

### M2/M4 test segment (southbound 5 Av, E 72 St to W 41 St)

Rebuild everything with `scripts/sumo/build_m2_m4.sh`. Generated
`.net.xml` files are not committed; the patch, check reports, and spec are.

**Segment and why.** Southbound 5 Av from the MTA timepoint at E 72 St
(stop 400124) to the timepoint at W 41 St (400518). M2 and M4 both run it
for the whole study window, the segment speed datasets report it as a
single timepoint pair for both routes (M2 ends at W 42 St, 400135, from
2024-08), and NYC DOT records a curbside bus or shared lane on all of it.
It is about 1.47 to 1.49 miles (MTA road distance). The full routes are not
modeled.

**OSM extract.** Overpass query (vehicular highway classes only) for the
bounding box 40.7480,-73.9880 to 40.7760,-73.9620, which adds a few blocks
of buffer on each side. Downloaded 2026-12-21T06:48Z. Saved to
`data/raw/osm/m2_m4_5av.osm` (2.1 MB, not committed).

**Base network** (`m2_m4_base.net.xml`): 1149 edges, 373 traffic light
junctions in the extract. The corridor between 72 St and 41 St is 34 edges,
2113 m of edge length (intersections add the remainder of the MTA
distance). Lane counts on corridor edges come from OSM `lanes` and vary:
15 edges with 3 lanes, 13 with 4, 6 with 5.

**Bus lanes.** The base network has no bus-only lanes on the corridor.
OSM tags bus lanes on only a few ways (about 57 to 59 St and 41 to 43 St),
and netconvert does not import them without `--osm.lane-access`. NYC DOT's
"Bus Lanes - Local Streets" dataset (data.cityofnewyork.us `ycrg-ses3`,
downloaded 2026-12-21T06:48Z) records on southbound 5 Av:

| extent (approx.) | DOT lane type | width | hours |
|------------------|---------------|-------|-------|
| 61 St to 34 St   | Curbside Bus Lane, red | Double | 24 hours, 7 days |
| 82 St to 61 St   | Curbside Shared Lane   | Single | 7 AM to 7 PM, Mon to Fri |

The patch (`scripts/sumo/patch_bus_lanes.py`, output
`data/sumo/m2_m4/bus_lanes.edg.xml`) is applied with
`netconvert --sumo-net-file base --edge-files patch`. It sets lanes 0 and 1
to `allow="bus"` on the 21 corridor edges DOT marks as a double bus lane,
and lane 0 on the 13 edges DOT marks as a shared lane. Lane 0 is the curb
lane: both MTA timepoint stops lie on the right side of travel
(`check_patched.json`, `stops`).

Assumption: DOT does not define "Shared Lane". Neither the dataset's data
dictionary (Data_Dictionary_BusLanes_LocalStreets.xlsx, which defines only
the position types Curbside, Offset, Median, Center Running) nor NYC DOT's
bus lane pages (checked 2026-12-21) give a definition. NYC's bus lane rules
let general traffic enter any bus lane to turn right at the next street or
a curb cut within 200 feet
(https://www.nyc.gov/html/brt/html/about/bus-lanes.shtml), so a "shared"
curb lane most likely means one that turning traffic also uses. It is
modeled as bus-only because all CityLab periods (weekdays 7 AM to 7 PM) fall
inside its hours; right-turn entry within 200 feet is not modeled on any
bus lane.
`--shared-lane-access general` leaves those edges unrestricted instead.
Right-turning general traffic is therefore not modeled using the curb lane.

**Signals.** netconvert guessed signals at the downstream end of 32 of the
34 corridor edges, one at every cross street. The two exceptions are short
edges inside a joined junction (`198924778#0` at about 61 St and
`195743336#6`, 0.2 m, at about 58 St). The list is in
`data/sumo/m2_m4/check_patched.json` (`corridor_signals`). Signal timings
are netconvert defaults, not NYC DOT timings.

**Coordinate check.** Network x/y is converted to lat/lon with an affine
fit on 637 nodes that keep their OSM ids: RMS error 0.10 m, max 0.71 m.

**Corridor spec** (`data/sumo/m2_m4/spec.json`, from
`scripts/sumo/build_corridor_spec.py`):

- route: 33 edges from the 72 St stop edge to the 41 St stop edge,
  2040 m of edge length;
- stops: the two timepoints only (400124 snapped 12.3 m to lane 0 of
  `1529544426#0`, 400518 snapped 2.3 m to `511699185#0`), 20 m each.
  Intermediate M2/M4 stops are not modeled; dwell at the two stops is a
  lumped calibration parameter;
- blockage sites: 28, one mid-block in lane 0 of every route edge at least
  40 m long that has no stop;
- headway: fallback 300 s; the observed `bus_headway_s` input per month and
  period overrides it;
- window: departures 0 to 3600 s, then 1800 s drain.

**Not modeled:** general traffic (no background demand), intermediate
stops, real signal timings, right turns across the bus lane, pedestrians.

## End-to-end SUMO check (M2/M4 test segment)

Run on 2026-12-21 with SUMO 1.29.0 (eclipse-sumo pip package) through
`SumoAdapter` and `data/sumo/m2_m4/spec.json`. Scenario: headway 280 s,
dwell 20 s per stop, blockage duration 300 s, seed 1.

**Runs and tripinfo.** SUMO runs in 0.3 to 0.5 s wall time per scenario.
13 buses complete (3600 s / 280 s), and `parse_tripinfo` reads them:
32,099.6 m in 6,444 s, 11.14 mph. Blocker vehicles are excluded from bus
speed by vType.

**Obstruction vehicles are inserted and stand in the curb lane.** At
3 per hour, 3 blockers ran; at 60 per hour, 56; at 300 per hour, 317. In
FCD output (60 per hour) each blocker stays at one position in lane 0 for
its whole stop (301 one-second steps, speed 0).

**They do not slow the buses.**

| obstruction rate | bus speed | mean bus timeLoss |
|------------------|-----------|-------------------|
| 0 per hour       | 11.143 mph | 273.4 s |
| 60 per hour      | 11.138 mph | 273.1 s |
| 300 per hour     | 11.133 mph | 273.5 s |

In the FCD output buses drive past stopped blockers in lane 1 at about
11 m/s (142 bus-steps beside a stopped blocker at 60 per hour). Over the
run, buses spent 3,710 steps in lane 0, 1,636 in lane 1, and 1,095 in lane
2, so mid-block they are often not in the curb lane at all.

**Why.** The network has no general traffic, so the lanes next to the bus
lane are empty and going around a blocker costs nothing. There are also no
intermediate stops pulling buses back to the curb. Disabling the buses'
speed-gain lane changes (diagnostic only, not kept) did not change the
result: 11.139, 11.141, 11.148 mph at 0, 3, and 60 per hour. A diagnostic
network that banned buses from lanes 1 and up could not route (no lane-0
connection at the 5-to-3 lane drop between `195743336#6` and
`988984235#0`), so it was not pursued.

**The generated obstruction files block as designed** when buses cannot
avoid the lane. `tests/test_sumo_integration.py` runs SUMO on a synthetic
1 km road: with one lane, 30 blockages per hour of 120 s cut bus speed from
21.55 to 11.96 mph; with two lanes and no other traffic, only to 21.35 mph.

**Consequence for the rediscovery test.** On this network the simulated
bus speed did not respond to the obstruction input. General traffic on
5 Av (NYC DOT counts), all GTFS stops with their stopping patterns, and
blockage sites weighted by violation location were then added (see
docs/decisions.md, section 6). With them, bus speed responds to obstruction
(pilot at 25 s dwell: 6.45 mph with none, 6.27 at 1.5/h, 6.10 at 6/h).
Run results: docs/results_ace_m2_m4.md.
