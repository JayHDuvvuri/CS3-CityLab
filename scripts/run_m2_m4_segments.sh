#!/usr/bin/env bash
# Final ACE rediscovery runs for the M2/M4 midtown segments (Option C plus the
# Option D sweep). Grid and seeds are documented in docs/results_ace_m2_m4.md.
set -euo pipefail
cd "$(dirname "$0")/.."
for cid in "$@"; do
  .venv/bin/python scripts/run_ace_rediscovery.py --data-dir data/ace_m2_m4 --corridor "$cid" \
    --param "bus_dwell_s@peak=50,60,70,80,90,100,110" --param "bus_dwell_s@off_peak=50,60,70,80,90,100,110" \
    --param "background_scale=0.3,0.6,0.9" \
    --obstruction-option fit_pre --pre-obstruction 0,0.5,1,2,4,8 --seeds 2 --workers "${WORKERS:-10}" \
    --sweep-reference-file "data/ace_m2_m4/warning_period_rates_${cid}.csv" \
    --sweep-reference-label "warning-period violation rate 2025-05-19 to 2025-07-17 (provisional choice)" \
    --out "results/ace_rediscovery_${cid}.json" > "results/run_${cid}.log" 2>&1
  echo "done $cid"
done
