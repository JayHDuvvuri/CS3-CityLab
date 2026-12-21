#!/usr/bin/env bash
# Build a SUMO network from an OSM extract for one corridor.
# Usage: scripts/sumo/build_network.sh <corridor.osm> <out_dir> <corridor_id> [extra netconvert args...]
#
# Writes <out_dir>/<corridor_id>.net.xml and <out_dir>/<corridor_id>.netconvert.log.
# Extra arguments are passed to netconvert unchanged (used for documented
# patches, e.g. --edge-files). See docs/sumo_network_build.md.
#
# --remove-edges.isolated is deliberately not used: in an earlier test it
# deleted every edge of a small linear network.
set -euo pipefail

if [ "$#" -lt 3 ]; then
    echo "usage: $0 <corridor.osm> <out_dir> <corridor_id> [extra netconvert args...]" >&2
    exit 2
fi
osm="$1"; out_dir="$2"; corridor_id="$3"; shift 3

if [ ! -f "$osm" ]; then
    echo "error: OSM file not found: $osm" >&2
    exit 1
fi

netconvert_bin="$(command -v netconvert || true)"
if [ -z "$netconvert_bin" ] && [ -n "${SUMO_HOME:-}" ] && [ -x "$SUMO_HOME/bin/netconvert" ]; then
    netconvert_bin="$SUMO_HOME/bin/netconvert"
fi
if [ -z "$netconvert_bin" ]; then
    echo "error: netconvert not found on PATH or in \$SUMO_HOME/bin (pip install eclipse-sumo)" >&2
    exit 1
fi

mkdir -p "$out_dir"
net="$out_dir/$corridor_id.net.xml"
log="$out_dir/$corridor_id.netconvert.log"

"$netconvert_bin" \
    --osm-files "$osm" \
    --output-file "$net" \
    --geometry.remove \
    --junctions.join \
    --ramps.guess \
    --tls.guess-signals true \
    --tls.discard-simple \
    --tls.join \
    --no-turnarounds true \
    --no-warnings \
    --output.street-names true \
    "$@" \
    >"$log" 2>&1 || { echo "error: netconvert failed, see $log" >&2; tail -20 "$log" >&2; exit 1; }

echo "wrote $net"
