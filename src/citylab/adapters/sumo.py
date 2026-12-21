"""SUMO backend.

All interaction with SUMO goes through three methods so that tests can run
without SUMO installed:

- ``_prepare_inputs``: write scenario-specific SUMO input files (TODO).
- ``_invoke``: run the SUMO binary as a subprocess.
- ``parse_tripinfo``: read SUMO's tripinfo XML output.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Iterable, Mapping, Sequence

from citylab.adapters.base import SimulatorAdapter, SimulatorError, SimulatorUnavailableError
from citylab.scenario import Scenario, SimulationResult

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

    ``sumo_config`` points at a prepared ``.sumocfg`` for the corridor
    (network, bus routes, background demand). Building that network for a
    real ACE corridor is outside this package and is still TODO.
    """

    name = "sumo"

    def __init__(
        self,
        sumo_config: Path | None = None,
        sumo_binary: str = "sumo",
        bus_vtypes: Sequence[str] = ("bus",),
        work_dir: Path | None = None,
        timeout_s: float = 3600.0,
    ) -> None:
        self.sumo_config = Path(sumo_config) if sumo_config else None
        self.sumo_binary = sumo_binary
        self.bus_vtypes = tuple(bus_vtypes)
        self.work_dir = Path(work_dir) if work_dir else None
        self.timeout_s = timeout_s

    def is_available(self) -> bool:
        return shutil.which(self.sumo_binary) is not None and self.sumo_config is not None

    def run(self, scenario: Scenario, params: Mapping[str, float]) -> SimulationResult:
        if not self.is_available():
            raise SimulatorUnavailableError(
                f"SUMO not available (binary={self.sumo_binary!r}, config={self.sumo_config})"
            )
        run_dir = Path(tempfile.mkdtemp(prefix="citylab_sumo_", dir=self.work_dir))
        additional = self._prepare_inputs(scenario, params, run_dir)
        tripinfo = run_dir / "tripinfo.xml"
        cmd = self.build_command(additional, tripinfo, scenario.seed)
        self._invoke(cmd)
        return self.check_result(parse_tripinfo(tripinfo, self.bus_vtypes))

    def build_command(
        self, additional_files: Sequence[Path], tripinfo_out: Path, seed: int
    ) -> list[str]:
        cmd = [
            self.sumo_binary,
            "-c", str(self.sumo_config),
            "--tripinfo-output", str(tripinfo_out),
            "--seed", str(seed),
            "--no-step-log", "true",
            "--no-warnings", "true",
        ]
        if additional_files:
            cmd += ["--additional-files", ",".join(str(p) for p in additional_files)]
        return cmd

    def _prepare_inputs(
        self, scenario: Scenario, params: Mapping[str, float], run_dir: Path
    ) -> list[Path]:
        """Write SUMO additional files encoding the scenario and parameters.

        TODO: map scenario inputs and fitted parameters onto SUMO objects for
        the chosen corridor, e.g.
          - bus-lane blockages as stops/parking on bus-lane edges, with
            frequency from the observed violation rate and duration from a
            fitted parameter;
          - driver/vehicle parameters (speedFactor, sigma) via vType overrides;
          - bus dwell times at stops.
        This depends on the corridor network, which does not exist yet.
        """
        raise NotImplementedError("SUMO scenario generation is not implemented yet (TODO)")

    def _invoke(self, cmd: Sequence[str]) -> None:
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=self.timeout_s, check=False
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise SimulatorError(f"SUMO failed to run: {exc}") from exc
        if proc.returncode != 0:
            raise SimulatorError(f"SUMO exited with {proc.returncode}: {proc.stderr.strip()[:2000]}")
