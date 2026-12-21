"""SUMO backend.

All interaction with SUMO goes through three methods so that tests can run
without SUMO installed:

- ``_prepare_inputs``: write scenario-specific SUMO input files
  (see ``sumo_inputs``).
- ``_invoke``: run the SUMO binary as a subprocess.
- ``parse_tripinfo``: read SUMO's tripinfo XML output.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Iterable, Mapping, Sequence

from citylab.adapters.base import SimulatorAdapter, SimulatorError, SimulatorUnavailableError
from citylab.adapters.sumo_inputs import BUS_VTYPE, TRIPINFO_FILE, SumoCorridorSpec, write_inputs
from citylab.scenario import Scenario, SimulationResult
from citylab.sumo_env import find_binary

MPS_TO_MPH = 3600.0 / 1609.344


def parse_tripinfo(path: Path, bus_vtypes: Iterable[str]) -> SimulationResult:
    """Compute mean bus speed from a SUMO tripinfo file.

    Speed is total bus distance divided by total bus travel time
    (sum(routeLength) / sum(duration)), i.e. distance-weighted, which matches
    how corridor-level average speeds are usually aggregated.
    """
    vtypes = set(bus_vtypes)
    total_m = 0.0
    total_s = 0.0
    n = 0
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError) as exc:
        raise SimulatorError(f"could not read tripinfo file {path}: {exc}") from exc
    for trip in root.iter("tripinfo"):
        if trip.get("vType") not in vtypes:
            continue
        length = float(trip.get("routeLength", "0"))
        duration = float(trip.get("duration", "0"))
        if duration <= 0 or length <= 0:
            continue
        total_m += length
        total_s += duration
        n += 1
    if n == 0:
        raise SimulatorError(f"no completed bus trips (vType in {sorted(vtypes)}) in {path}")
    return SimulationResult(
        mean_bus_speed_mph=(total_m / total_s) * MPS_TO_MPH,
        n_bus_trips=n,
        metadata={"total_distance_m": total_m, "total_time_s": total_s},
    )


class SumoAdapter(SimulatorAdapter):
    """Runs a corridor scenario in SUMO and reports bus speed.

    ``spec`` describes the corridor network, bus service, and blockage sites
    (see ``sumo_inputs.SumoCorridorSpec``). For each run the adapter writes a
    fresh .sumocfg, bus route file, and additional file into a temporary run
    directory, so runs never share mutable state.
    """

    name = "sumo"

    def __init__(
        self,
        spec: SumoCorridorSpec | None = None,
        sumo_binary: str = "sumo",
        bus_vtypes: Sequence[str] = (BUS_VTYPE,),
        work_dir: Path | None = None,
        timeout_s: float = 3600.0,
    ) -> None:
        self.spec = spec
        self.sumo_binary = sumo_binary
        self.bus_vtypes = tuple(bus_vtypes)
        self.work_dir = Path(work_dir) if work_dir else None
        self.timeout_s = timeout_s

    def _resolved_binary(self) -> str | None:
        return find_binary(self.sumo_binary) if os.sep not in self.sumo_binary else (
            self.sumo_binary if shutil.which(self.sumo_binary) else None
        )

    def is_available(self) -> bool:
        return self._resolved_binary() is not None and self.spec is not None

    def run(self, scenario: Scenario, params: Mapping[str, float]) -> SimulationResult:
        if not self.is_available():
            raise SimulatorUnavailableError(
                f"SUMO not available (binary={self.sumo_binary!r}, spec={'set' if self.spec else 'missing'})"
            )
        run_dir = Path(tempfile.mkdtemp(prefix="citylab_sumo_", dir=self.work_dir))
        config = self._prepare_inputs(scenario, params, run_dir)
        tripinfo = run_dir / TRIPINFO_FILE
        self._invoke(self.build_command(config, tripinfo, scenario.seed))
        return self.check_result(parse_tripinfo(tripinfo, self.bus_vtypes))

    def build_command(self, config: Path, tripinfo_out: Path, seed: int) -> list[str]:
        return [
            self._resolved_binary() or self.sumo_binary,
            "-c", str(config),
            "--tripinfo-output", str(tripinfo_out),
            "--seed", str(seed),
            "--no-step-log", "true",
            "--no-warnings", "true",
        ]

    def _prepare_inputs(self, scenario: Scenario, params: Mapping[str, float], run_dir: Path) -> Path:
        """Write .sumocfg, bus routes, and scenario additional file; return the .sumocfg path."""
        if self.spec is None:
            raise SimulatorUnavailableError("no SUMO corridor spec configured")
        return write_inputs(self.spec, scenario, params, run_dir)

    def _invoke(self, cmd: Sequence[str]) -> None:
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=self.timeout_s, check=False
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise SimulatorError(f"SUMO failed to run: {exc}") from exc
        if proc.returncode != 0:
            raise SimulatorError(f"SUMO exited with {proc.returncode}: {proc.stderr.strip()[:2000]}")
