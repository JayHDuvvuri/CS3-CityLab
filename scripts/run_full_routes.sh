#!/usr/bin/env bash
# ACE rediscovery (Option C) on every full-route M2/M4 segment. Lighter grid
# and one seed per scenario to keep total compute near 2.5 hours; documented
# in docs/results_full_routes.md.
set -uo pipefail
cd "$(dirname "$0")/.."
mkdir -p results/full
for cid in $(tail -n +2 data/ace_m2_m4_full/corridors.csv | cut -d, -f1); do
  if [ -s "results/full/${cid}.json" ]; then echo "skip $cid"; continue; fi
  .venv/bin/python scripts/run_ace_rediscovery.py --data-dir data/ace_m2_m4_full --corridor "$cid" \
    --param "bus_dwell_s@peak=10,30,60,90,120,180,240" --param "bus_dwell_s@off_peak=10,30,60,90,120,180,240" \
    --param "background_scale=0.1,0.3,0.6" \
    --obstruction-option fit_pre --pre-obstruction 0,1,2,4 --seeds 1 --workers "${WORKERS:-10}" \
    --out "results/full/${cid}.json" > "results/full/run_${cid}.log" 2>&1
  echo "done $cid exit=$?"
done
echo "ALL DONE"
