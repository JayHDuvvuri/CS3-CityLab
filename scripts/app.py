#!/usr/bin/env python3
"""Open the CityLab web app: pick blocks on a map, test a curb change, see the result.

Usage:
    .venv/bin/python scripts/app.py [--port 8321] [--no-browser]

Runs on this computer only (127.0.0.1). Finished tests are saved in
results/app/. Needs SUMO (eclipse-sumo) and the app extra
(`pip install -e '.[app]'`), the corridor networks
(scripts/sumo/build_segments.py), and the calibration results
(scripts/run_m2_m4_segments.sh).
"""

from __future__ import annotations

import argparse
import os
import webbrowser
from pathlib import Path

from citylab.app.server import make_server
from citylab.sumo_env import find_binary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="CityLab web app")
    ap.add_argument("--port", type=int, default=8321)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args(argv)
    if find_binary("sumo") is None:
        raise SystemExit("SUMO not found. Install it with: .venv/bin/pip install eclipse-sumo")
    os.chdir(Path(__file__).resolve().parents[1])  # data and results paths are relative to the repo
    try:
        server = make_server(args.port, Path("results/app"))
    except OSError as exc:
        raise SystemExit(f"Can't use port {args.port}: {exc.strerror}. Try --port {args.port + 1}")
    url = f"http://127.0.0.1:{server.server_address[1]}"
    print(f"CityLab is running at {url}  (Ctrl+C to stop)", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        server.store.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
