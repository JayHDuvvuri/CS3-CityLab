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
