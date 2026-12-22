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
from citylab.adapters.sumo_inputs import BUS_VTYPE, LOADING_VTYPE, TRIPINFO_FILE, SumoCorridorSpec, write_inputs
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
    durations: list[float] = []
    lengths: list[float] = []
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
        durations.append(duration)
        lengths.append(length)
    if n == 0:
        raise SimulatorError(f"no completed bus trips (vType in {sorted(vtypes)}) in {path}")
    return SimulationResult(
        mean_bus_speed_mph=(total_m / total_s) * MPS_TO_MPH,
        n_bus_trips=n,
        metadata={"total_distance_m": total_m, "total_time_s": total_s,
                  "trip_durations_s": tuple(durations), "trip_lengths_m": tuple(lengths)},
    )


def deliveries_served_per_hour(tripinfo: Path, begin_s: float, end_s: float) -> float:
    """Loading vehicles per hour that got a spot between ``begin_s`` and ``end_s``.

    A site holds one vehicle, so SUMO keeps later arrivals waiting outside the
    network until it is free. Above capacity this is lower than the requested
    loading rate, and vehicles that never got in delay nobody.
    """
    n = sum(1 for t in ET.parse(tripinfo).getroot().iter("tripinfo")
            if t.get("vType") == LOADING_VTYPE and begin_s <= float(t.get("depart", "-1")) < end_s)
    return n * 3600.0 / (end_s - begin_s)


def parse_diagnostics(run_dir: Path, bus_vtypes: Iterable[str], spec) -> dict:
    """Per-edge bus and all-traffic measures, and bus lane changes, from one run.

    Edge measures are SUMO edgeData totals for the run (one interval):
    bus timeLoss and waitingTime are summed over buses; occupancy (%) and
    speed (m/s) are for all vehicles.
    """
    vt = set(bus_vtypes)
    edges: dict[str, dict] = {}
    for fname, prefix in (("edges_bus.xml", "bus_"), ("edges_all.xml", "all_")):
        path = run_dir / fname
        if not path.exists():
            continue
        for e in ET.parse(path).getroot().iter("edge"):
            d = edges.setdefault(e.get("id"), {})
            for k in ("timeLoss", "waitingTime", "traveltime", "occupancy", "speed", "entered", "sampledSeconds"):
                if e.get(k) is not None:
                    d[prefix + k] = float(e.get(k))
    lc = run_dir / "lanechanges.xml"
    n_lc = 0
    if lc.exists():
        n_lc = sum(1 for c in ET.parse(lc).getroot().iter("change") if c.get("type") in vt)
    loading_edges = sorted({s.lane.rsplit("_", 1)[0] for s in getattr(spec, "loading_sites", ())})
    return {"edges": edges, "bus_lane_changes": n_lc, "route_edges": list(spec.bus_route_edges),
            "loading_edges": loading_edges}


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
        diagnostics: bool = False,
        keep_run_dirs: bool = False,
    ) -> None:
        self.diagnostics = diagnostics
        self.keep_run_dirs = keep_run_dirs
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
        try:
            config = self._prepare_inputs(scenario, params, run_dir)
            tripinfo = run_dir / TRIPINFO_FILE
            cmd = self.build_command(config, tripinfo, scenario.seed)
            if self.diagnostics:
                cmd += self._diagnostic_options(run_dir)
            self._invoke(cmd)
            result = self.check_result(parse_tripinfo(tripinfo, self.bus_vtypes))
            served = deliveries_served_per_hour(tripinfo, self.spec.begin_s, self.spec.end_s)
            result = SimulationResult(result.mean_bus_speed_mph, result.n_bus_trips,
                                      {**result.metadata, "deliveries_served_per_h": served})
            if self.diagnostics:
                meta = dict(result.metadata)
                meta["diagnostics"] = parse_diagnostics(run_dir, self.bus_vtypes, self.spec)
                result = SimulationResult(result.mean_bus_speed_mph, result.n_bus_trips, meta)
            return result
        finally:
            # each run writes about 1 MB; a calibration makes thousands of runs
            if not self.keep_run_dirs:
                shutil.rmtree(run_dir, ignore_errors=True)

    def apply_curb_change(self, change) -> "SumoAdapter":
        """Adapter for the same corridor with a proposed curb change's sites added.

        ``change.sites`` are (lane id, position, weight) in this network.
        Obstruction and loading vehicles become explicit departures from
        separate random streams (``explicit_events``), so for a given seed
        every use level sees the same obstruction events.
        """
        from dataclasses import replace

        from citylab.adapters.sumo_inputs import BlockageSite

        if self.spec is None:
            raise SimulatorUnavailableError("no SUMO corridor spec configured")
        sites = tuple(BlockageSite(s.location, s.pos, s.weight) for s in change.sites)
        # common random numbers: obstruction events must not move when the loading rate changes
        return SumoAdapter(spec=replace(self.spec, loading_sites=sites, explicit_events=True), sumo_binary=self.sumo_binary,
                           bus_vtypes=self.bus_vtypes, work_dir=self.work_dir, timeout_s=self.timeout_s,
                           diagnostics=self.diagnostics, keep_run_dirs=self.keep_run_dirs)

    def _diagnostic_options(self, run_dir: Path) -> list[str]:
        add = run_dir / "diagnostics.add.xml"
        root = ET.Element("additional")
        ET.SubElement(root, "edgeData", id="bus", file=str(run_dir / "edges_bus.xml"),
                      vTypes=" ".join(self.bus_vtypes), excludeEmpty="true")
        ET.SubElement(root, "edgeData", id="all", file=str(run_dir / "edges_all.xml"), excludeEmpty="true")
        ET.ElementTree(root).write(add, encoding="UTF-8", xml_declaration=True)
        config_adds = ET.parse(next(run_dir.glob("*.sumocfg"))).getroot().find("input/additional-files").get("value")
        return ["--additional-files", f"{config_adds},{add}", "--lanechange-output", str(run_dir / "lanechanges.xml")]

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
