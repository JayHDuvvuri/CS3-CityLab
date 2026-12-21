#!/usr/bin/env bash
# Rebuild the M2/M4 test-segment network and corridor spec from scratch.
# Downloads the OSM extract (Overpass) and NYC DOT bus lanes (ycrg-ses3) into
# data/raw/ if they are missing. Needs scripts/fetch_ace_data.py to have run
# first (violations and GTFS). See docs/sumo_network_build.md.
set -euo pipefail
cd "$(dirname "$0")/../.."
PY=.venv/bin/python
export SUMO_HOME="${SUMO_HOME:-$($PY -m citylab.sumo_env)}"
export PATH="$PWD/.venv/bin:$PATH"

RAW=data/raw
OUT=data/sumo/m2_m4
mkdir -p "$RAW/osm" "$RAW/nycdot" "$OUT"

QUERY='[out:xml][timeout:120];(way["highway"~"^(motorway|trunk|primary|secondary|tertiary|unclassified|residential)(_link)?$"](40.7480,-73.9880,40.7760,-73.9620););(._;>;);out meta;'
if [ ! -s "$RAW/osm/m2_m4_5av.osm" ]; then
    echo "$QUERY" > "$RAW/osm/query.overpassql"
    curl -sf -m 300 -A "citylab-osm-extract/0.1" --data-urlencode "data@$RAW/osm/query.overpassql" \
        -o "$RAW/osm/m2_m4_5av.osm" https://overpass-api.de/api/interpreter
    date -u +%FT%TZ > "$RAW/osm/downloaded_at.txt"
fi
DOT="$RAW/nycdot/bus_lanes_5av_madison_ycrg-ses3.json"
if [ ! -s "$DOT" ]; then
    curl -sf -m 120 -G "https://data.cityofnewyork.us/resource/ycrg-ses3.json" \
        --data-urlencode "\$where=upper(street) like '%5 AV%' OR upper(street) like '%FIFTH%' OR upper(street) like '%MADISON%'" \
        --data-urlencode "\$limit=5000" -o "$DOT"
    date -u +%FT%TZ > "$RAW/nycdot/downloaded_at.txt"
fi

CHECK_ARGS=(--street "5th Avenue" --dot-street "5 AVENUE" --lat-min 40.7532 --lat-max 40.7725
            --stop 40.772446,-73.967247 --stop 40.753191,-73.981154)

scripts/sumo/build_network.sh "$RAW/osm/m2_m4_5av.osm" "$OUT" m2_m4_base
$PY scripts/sumo/check_network.py "$OUT/m2_m4_base.net.xml" "$RAW/osm/m2_m4_5av.osm" "$DOT" "${CHECK_ARGS[@]}" \
    --json "$OUT/check_base.json" > /dev/null
$PY scripts/sumo/patch_bus_lanes.py "$OUT/check_base.json" "$DOT" "$OUT/bus_lanes.edg.xml" --shared-lane-access bus
netconvert --sumo-net-file "$OUT/m2_m4_base.net.xml" --edge-files "$OUT/bus_lanes.edg.xml" \
    -o "$OUT/m2_m4.net.xml" --no-warnings
$PY scripts/sumo/check_network.py "$OUT/m2_m4.net.xml" "$RAW/osm/m2_m4_5av.osm" "$DOT" "${CHECK_ARGS[@]}" \
    --json "$OUT/check_patched.json" > /dev/null
$PY scripts/sumo/build_corridor_spec.py "$OUT/m2_m4.net.xml" "$RAW/osm/m2_m4_5av.osm" "$OUT/check_patched.json" \
    "$OUT/spec.json" --gtfs "$RAW/gtfs/manhattan" --routes M2,M4 --first-stop 400124 --last-stop 400135 \
    --violations "$RAW/violations_kh8p-hcbm.csv" --violations-from 2025-08-01 --violations-to 2026-05-01
echo "built $OUT"
