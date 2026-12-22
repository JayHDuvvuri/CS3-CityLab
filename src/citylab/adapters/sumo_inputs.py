"""Corridor description and SUMO input file generation.

This module only writes XML. It does not call SUMO, so it can be tested
without SUMO installed. The generated files have not yet been run against a
real corridor network.

Per run, three files are written:

- ``buses.rou.xml``: the bus vType, bus route, one bus flow per service
  (stopping pattern), and optionally a flow of general traffic. Dwell time is the stop ``duration``. (Vehicle stops must sit
  on the vehicle, so dwell lives in the route file, not the additional file.)
- ``scenario.add.xml``: bus stop definitions and bus-lane obstructions.
  Each obstruction is a short vehicle that departs at a blockage site, stops
  in the bus lane for ``blockage_duration_s``, then leaves.
- ``corridor.sumocfg``: ties the network, route files, additional file,
  time window, and tripinfo output together.
"""

from __future__ import annotations

import json
import random
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from citylab.scenario import (
    BACKGROUND_INPUT,
    CROSS_STREET_INPUT,
    DWELL_INDEX_INPUT,
    DWELL_INPUT,
    HEADWAY_INPUT,
    LOADING_DURATION_INPUT,
    LOADING_RATE_INPUT,
    OBSTRUCTION_INPUT,
    Scenario,
)

BUS_VTYPE = "bus"
BLOCKER_VTYPE = "bus_lane_blocker"
BACKGROUND_VTYPE = "background"
# Display colors (sumo-gui and FCD viewers only; no effect on simulation),
# matching the demo video: bus blue, delivery orange, obstruction dark ink,
# other traffic grey (dataviz reference palette).
VTYPE_COLORS = {"bus": "42,120,214", "loading_vehicle": "235,104,52", "bus_lane_blocker": "61,60,57",
                "background": "169,168,162"}
LOADING_VTYPE = "loading_vehicle"
DEFAULT_LOADING_DURATION_S = 600.0

# Fitted parameters the SUMO adapter understands. Anything else is rejected
# so a typo in a calibration grid cannot be silently ignored.
PARAM_BLOCKAGE_DURATION = "blockage_duration_s"
PARAM_DWELL = DWELL_INPUT
PARAM_BUS_SPEED_FACTOR = "bus_speed_factor"
PARAM_BUS_SIGMA = "bus_sigma"
PARAM_BACKGROUND_SCALE = "background_scale"
SUPPORTED_PARAMS = frozenset(
    {PARAM_BLOCKAGE_DURATION, PARAM_DWELL, PARAM_BUS_SPEED_FACTOR, PARAM_BUS_SIGMA, PARAM_BACKGROUND_SCALE}
)

ROUTES_FILE = "buses.rou.xml"
ADDITIONAL_FILE = "scenario.add.xml"
CONFIG_FILE = "corridor.sumocfg"
TRIPINFO_FILE = "tripinfo.xml"


class SumoSpecError(ValueError):
    """Corridor spec or scenario cannot be turned into SUMO inputs."""


def split_lane_id(lane: str) -> tuple[str, int]:
    """Split a SUMO lane id ``<edge>_<index>`` into edge id and lane index."""
    edge, sep, idx = lane.rpartition("_")
    if not sep or not edge or not idx.isdigit():
        raise SumoSpecError(f"lane id must look like <edge>_<index>, got {lane!r}")
    return edge, int(idx)


@dataclass(frozen=True)
class BusStopSpec:
    id: str
    lane: str
    start_pos: float
    end_pos: float


@dataclass(frozen=True)
class BlockageSite:
    """A place in a bus lane where obstructions are placed. ``pos`` is metres from lane start.

    ``weight`` sets the site's share of the corridor obstruction rate
    (rate x weight / sum of weights). Equal weights split it evenly.
    """

    lane: str
    pos: float
    weight: float = 1.0


@dataclass(frozen=True)
class BusService:
    """One stopping pattern. ``share`` is its fraction of all bus trips."""

    id: str
    stop_ids: tuple[str, ...]
    share: float


@dataclass(frozen=True)
class SumoCorridorSpec:
    """Everything corridor-specific the SUMO adapter needs.

    ``default_dwell_s`` has no default on purpose: dwell must come from a
    scenario input, a fitted parameter, or an explicit corridor value.
    ``blocker_vclass`` defaults to ``bus`` because that is the vehicle class a
    bus-only lane is guaranteed to permit. Blockers use their own vType id,
    so they are excluded from bus speed.
    """

    net_file: Path
    bus_route_edges: tuple[str, ...]
    bus_stops: tuple[BusStopSpec, ...]
    blockage_sites: tuple[BlockageSite, ...]
    bus_headway_s: float
    begin_s: float = 0.0
    end_s: float = 3600.0
    background_route_files: tuple[Path, ...] = ()
    default_dwell_s: float | None = None
    blocker_vclass: str = "bus"
    blocker_length_m: float = 6.5
    drain_s: float = 0.0
    """Extra simulated time after ``end_s`` with no new departures, so buses
    that depart near the end can finish (unfinished trips are not in tripinfo)."""
    bus_services: tuple[BusService, ...] = ()
    """Stopping patterns. Empty means one service stopping at every bus stop."""
    background_route_edges: tuple[str, ...] = ()
    """Path for generated general traffic. Empty means ``bus_route_edges``."""
    cross_routes: tuple[tuple[str, ...], ...] = ()
    """Cross-street through paths (edge lists); each gets the cross-street volume."""
    additional_files: tuple[Path, ...] = ()
    """Extra SUMO additional files, e.g. coordinated signal offsets."""
    explicit_events: bool = False
    """Generate obstruction and loading vehicles as explicit departures drawn
    by CityLab (Poisson arrivals, separate random streams seeded from the
    scenario seed) instead of SUMO probability flows. Runs that differ only
    in the loading rate then share the same obstruction events (common
    random numbers), which stress tests need."""
    loading_sites: tuple[BlockageSite, ...] = ()
    """Sites of a proposed curb or loading change (see citylab.stress). Used by
    the ``loading_events_per_hour`` input; empty means no proposal."""
    blockage_durations: tuple[tuple[float, float], ...] = ()
    """Observed blockage duration classes as (duration_s, share). Used when the
    ``blockage_duration_s`` parameter is not given; each site gets one
    obstruction flow per class."""
    extra: Mapping[str, object] = field(default_factory=dict)

    def services(self) -> tuple[BusService, ...]:
        if self.bus_services:
            return self.bus_services
        return (BusService("bus", tuple(s.id for s in self.bus_stops), 1.0),)

    def __post_init__(self) -> None:
        if not self.bus_route_edges:
            raise SumoSpecError("bus_route_edges is empty")
        if self.bus_headway_s <= 0:
            raise SumoSpecError("bus_headway_s must be positive")
        if self.end_s <= self.begin_s:
            raise SumoSpecError("end_s must be after begin_s")
        if self.drain_s < 0:
            raise SumoSpecError("drain_s must be >= 0")
        for stop in self.bus_stops:
            split_lane_id(stop.lane)
            if not 0 <= stop.start_pos < stop.end_pos:
                raise SumoSpecError(f"bus stop {stop.id!r}: need 0 <= start_pos < end_pos")
        for site in self.blockage_sites:
            split_lane_id(site.lane)
            if site.pos < 0:
                raise SumoSpecError(f"blockage site on {site.lane!r}: pos must be >= 0")
            if not site.weight > 0:
                raise SumoSpecError(f"blockage site on {site.lane!r}: weight must be > 0")
        for site in self.loading_sites:
            split_lane_id(site.lane)
            if site.pos < 0 or not site.weight > 0:
                raise SumoSpecError(f"loading site on {site.lane!r}: need pos >= 0 and weight > 0")
        if self.blockage_durations:
            total = sum(sh for _, sh in self.blockage_durations)
            if any(d <= 0 or sh <= 0 for d, sh in self.blockage_durations) or abs(total - 1.0) > 1e-6:
                raise SumoSpecError("blockage_durations need positive durations and shares summing to 1")
        stop_ids = {s.id for s in self.bus_stops}
        if self.bus_services:
            total = sum(sv.share for sv in self.bus_services)
            if any(sv.share <= 0 for sv in self.bus_services) or abs(total - 1.0) > 1e-6:
                raise SumoSpecError(f"bus service shares must be > 0 and sum to 1, got {total}")
            for sv in self.bus_services:
                unknown = [i for i in sv.stop_ids if i not in stop_ids]
                if unknown:
                    raise SumoSpecError(f"bus service {sv.id!r} uses unknown stops {unknown}")

    @classmethod
    def from_json(cls, path: Path | str) -> "SumoCorridorSpec":
        """Load a spec. Relative file paths are resolved against the JSON file's directory."""
        path = Path(path)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SumoSpecError(f"cannot read SUMO corridor spec {path}: {exc}") from exc
        base = path.parent

        def resolve(p: str) -> Path:
            q = Path(p)
            return q if q.is_absolute() else base / q

        try:
            return cls(
                net_file=resolve(raw["net_file"]),
                bus_route_edges=tuple(raw["bus_route_edges"]),
                bus_stops=tuple(BusStopSpec(**s) for s in raw.get("bus_stops", [])),
                blockage_sites=tuple(BlockageSite(**s) for s in raw.get("blockage_sites", [])),
                bus_headway_s=float(raw["bus_headway_s"]),
                begin_s=float(raw.get("begin_s", 0.0)),
                end_s=float(raw.get("end_s", 3600.0)),
                background_route_files=tuple(resolve(p) for p in raw.get("background_route_files", [])),
                default_dwell_s=raw.get("default_dwell_s"),
                blocker_vclass=raw.get("blocker_vclass", "bus"),
                blocker_length_m=float(raw.get("blocker_length_m", 6.5)),
                drain_s=float(raw.get("drain_s", 0.0)),
                bus_services=tuple(
                    BusService(sv["id"], tuple(sv["stop_ids"]), float(sv["share"]))
                    for sv in raw.get("bus_services", [])
                ),
                background_route_edges=tuple(raw.get("background_route_edges", [])),
                cross_routes=tuple(tuple(r) for r in raw.get("cross_routes", [])),
                additional_files=tuple(resolve(p) for p in raw.get("additional_files", [])),
                loading_sites=tuple(BlockageSite(**x) for x in raw.get("loading_sites", [])),
                explicit_events=bool(raw.get("explicit_events", False)),
                blockage_durations=tuple(
                    (float(c["duration_s"]), float(c["share"])) for c in raw.get("blockage_durations", [])
                ),
            )
        except (KeyError, TypeError) as exc:
            raise SumoSpecError(f"{path}: invalid SUMO corridor spec: {exc}") from exc


def resolve_dwell(spec: SumoCorridorSpec, scenario: Scenario, params: Mapping[str, float]) -> float:
    """Dwell time: scenario input, else fitted parameter, else corridor default,
    times the ``dwell_index`` input (default 1)."""
    index = float(scenario.inputs.get(DWELL_INDEX_INPUT, 1.0))
    if index <= 0:
        raise SumoSpecError(f"{DWELL_INDEX_INPUT} must be positive, got {index}")
    for value in (scenario.inputs.get(DWELL_INPUT), params.get(PARAM_DWELL), spec.default_dwell_s):
        if value is not None:
            if value < 0:
                raise SumoSpecError(f"dwell time must be >= 0, got {value}")
            return float(value) * index
    raise SumoSpecError(
        f"no dwell time: set scenario input {DWELL_INPUT!r}, parameter {PARAM_DWELL!r}, or default_dwell_s"
    )


def _fmt(x: float) -> str:
    return f"{x:.6g}"


def _write(root: ET.Element, path: Path) -> Path:
    ET.indent(root)
    ET.ElementTree(root).write(path, encoding="UTF-8", xml_declaration=True)
    return path


def write_bus_routes(spec: SumoCorridorSpec, scenario: Scenario, params: Mapping[str, float], path: Path) -> Path:
    dwell = resolve_dwell(spec, scenario, params)
    root = ET.Element("routes")
    vtype = ET.SubElement(root, "vType", id=BUS_VTYPE, vClass="bus", color=VTYPE_COLORS["bus"])
    if PARAM_BUS_SPEED_FACTOR in params:
        vtype.set("speedFactor", _fmt(params[PARAM_BUS_SPEED_FACTOR]))
    if PARAM_BUS_SIGMA in params:
        vtype.set("sigma", _fmt(params[PARAM_BUS_SIGMA]))
    ET.SubElement(root, "route", id="bus_route", edges=" ".join(spec.bus_route_edges))
    headway = float(scenario.inputs.get(HEADWAY_INPUT, spec.bus_headway_s))
    if headway <= 0:
        raise SumoSpecError(f"{HEADWAY_INPUT} must be positive, got {headway}")
    order = {s.id: i for i, s in enumerate(spec.bus_stops)}
    services = spec.services()
    for sv in services:
        # each service runs at its share of the combined frequency
        flow = ET.SubElement(
            root, "flow", id="bus_flow" if len(services) == 1 else f"bus_{sv.id}",
            type=BUS_VTYPE, route="bus_route",
            begin=_fmt(spec.begin_s), end=_fmt(spec.end_s), period=_fmt(headway / sv.share),
            departLane="best",
        )
        for sid in sorted(sv.stop_ids, key=order.__getitem__):
            ET.SubElement(flow, "stop", busStop=sid, duration=_fmt(dwell))

    scale = float(params.get(PARAM_BACKGROUND_SCALE, 1.0))
    volume = float(scenario.inputs.get(BACKGROUND_INPUT, 0.0)) * scale
    cross = float(scenario.inputs.get(CROSS_STREET_INPUT, 0.0)) * scale
    if volume < 0 or cross < 0:
        raise SumoSpecError(f"background volumes must be >= 0, got {volume}, {cross}")
    if (volume > 0) or (cross > 0 and spec.cross_routes):
        ET.SubElement(root, "vType", id=BACKGROUND_VTYPE, vClass="passenger", color=VTYPE_COLORS["background"])
    if cross > 0:
        for i, edges in enumerate(spec.cross_routes):
            ET.SubElement(root, "route", id=f"cross_route_{i}", edges=" ".join(edges))
            ET.SubElement(
                root, "flow", id=f"cross_{i}", type=BACKGROUND_VTYPE, route=f"cross_route_{i}",
                begin=_fmt(spec.begin_s), end=_fmt(spec.end_s), vehsPerHour=_fmt(cross),
                departLane="best", departSpeed="max",
            )
    if volume > 0:
        edges = spec.background_route_edges or spec.bus_route_edges
        ET.SubElement(root, "route", id="background_route", edges=" ".join(edges))
        ET.SubElement(
            root, "flow", id="background", type=BACKGROUND_VTYPE, route="background_route",
            begin=_fmt(spec.begin_s), end=_fmt(spec.end_s), vehsPerHour=_fmt(volume),
            departLane="best", departSpeed="max",
        )
    return _write(root, path)


def write_additional(spec: SumoCorridorSpec, scenario: Scenario, params: Mapping[str, float], path: Path) -> Path:
    """Bus stops plus obstruction flows.

    The corridor-wide obstruction rate (events/hour) is split across
    blockage sites in proportion to their weights. Each site gets a flow with
    per-second departure probability ``rate_per_site / 3600``, which
    approximates Poisson arrivals.
    """
    root = ET.Element("additional")
    for stop in spec.bus_stops:
        ET.SubElement(
            root, "busStop", id=stop.id, lane=stop.lane,
            startPos=_fmt(stop.start_pos), endPos=_fmt(stop.end_pos),
        )

    rate = float(scenario.inputs.get(OBSTRUCTION_INPUT, 0.0))
    if rate < 0:
        raise SumoSpecError(f"{OBSTRUCTION_INPUT} must be >= 0, got {rate}")
    if rate > 0:
        if not spec.blockage_sites:
            raise SumoSpecError("obstruction rate > 0 but the corridor spec has no blockage_sites")
        if PARAM_BLOCKAGE_DURATION in params:
            classes = ((float(params[PARAM_BLOCKAGE_DURATION]), 1.0),)
        elif spec.blockage_durations:
            classes = spec.blockage_durations
        else:
            raise SumoSpecError(
                f"obstruction rate > 0 needs parameter {PARAM_BLOCKAGE_DURATION!r} or spec blockage_durations"
            )
        if any(d <= 0 for d, _ in classes):
            raise SumoSpecError(f"{PARAM_BLOCKAGE_DURATION} must be positive, got {classes}")
        total_w = sum(site.weight for site in spec.blockage_sites)
        probs = [rate * site.weight / total_w / 3600.0 for site in spec.blockage_sites]
        if max(probs) > 1:
            raise SumoSpecError(f"obstruction rate {rate}/h is too high for {len(spec.blockage_sites)} site(s)")
        ET.SubElement(
            root, "vType", id=BLOCKER_VTYPE, vClass=spec.blocker_vclass,
            length=_fmt(spec.blocker_length_m), color=VTYPE_COLORS["bus_lane_blocker"],
        )
        if spec.explicit_events:
            _explicit_vehicles(root, spec, BLOCKER_VTYPE, "blocker", spec.blockage_sites, rate, classes,
                               random.Random(f"{scenario.seed}-obstruction"))
            _write_loading(spec, scenario, root)
            _sort_vehicles(root)
            return _write(root, path)
        for i, (site, prob) in enumerate(zip(spec.blockage_sites, probs)):
            edge, lane_idx = split_lane_id(site.lane)
            front = site.pos + spec.blocker_length_m
            ET.SubElement(root, "route", id=f"blocker_route_{i}", edges=edge)
            for j, (duration, share) in enumerate(classes):
                flow = ET.SubElement(
                    root, "flow", id=f"blocker_{i}" if len(classes) == 1 else f"blocker_{i}_{j}",
                    type=BLOCKER_VTYPE, route=f"blocker_route_{i}",
                    begin=_fmt(spec.begin_s), end=_fmt(spec.end_s), probability=_fmt(prob * share),
                    departLane=str(lane_idx), departPos=_fmt(front), departSpeed="0",
                )
                ET.SubElement(
                    flow, "stop", lane=site.lane, startPos=_fmt(site.pos), endPos=_fmt(front),
                    duration=_fmt(duration), parking="false",
                )
    _write_loading(spec, scenario, root)
    _sort_vehicles(root)
    return _write(root, path)


def _sort_vehicles(root: ET.Element) -> None:
    """Put explicit vehicles after all other elements, in departure order."""
    vehicles = root.findall("vehicle")
    for v in vehicles:
        root.remove(v)
    for v in sorted(vehicles, key=lambda v: float(v.get("depart"))):
        root.append(v)


def _poisson_times(rng: random.Random, rate_per_h: float, begin: float, end: float) -> list[float]:
    out, t = [], begin
    if rate_per_h <= 0:
        return out
    while True:
        t += rng.expovariate(rate_per_h / 3600.0)
        if t >= end:
            return out
        out.append(round(t, 1))


def _explicit_vehicles(root: ET.Element, spec: SumoCorridorSpec, vtype: str, prefix: str, sites, rate: float,
                       classes, rng: random.Random) -> None:
    """Standing vehicles at ``sites`` as explicit departures, sorted by time."""
    total_w = sum(site.weight for site in sites)
    vehicles = []
    for i, site in enumerate(sites):
        edge, lane_idx = split_lane_id(site.lane)
        ET.SubElement(root, "route", id=f"{prefix}_route_{i}", edges=edge)
        for j, (duration, share) in enumerate(classes):
            for t in _poisson_times(rng, rate * site.weight / total_w * share, spec.begin_s, spec.end_s):
                vehicles.append((t, i, j, site, lane_idx, duration))
    vehicles.sort(key=lambda v: (v[0], v[1], v[2]))
    for k, (t, i, j, site, lane_idx, duration) in enumerate(vehicles):
        front = site.pos + spec.blocker_length_m
        veh = ET.SubElement(root, "vehicle", id=f"{prefix}_{k}", type=vtype, route=f"{prefix}_route_{i}",
                            depart=_fmt(t), departLane=str(lane_idx), departPos=_fmt(front), departSpeed="0")
        ET.SubElement(veh, "stop", lane=site.lane, startPos=_fmt(site.pos), endPos=_fmt(front),
                      duration=_fmt(duration), parking="false")


def _write_loading(spec: SumoCorridorSpec, scenario: Scenario, root: ET.Element) -> None:
    """Vehicles using a proposed curb or loading site: same mechanics as
    obstructions (stand in the lane for the loading duration), separate
    vType so they can be told apart in outputs."""
    rate = float(scenario.inputs.get(LOADING_RATE_INPUT, 0.0))
    if rate < 0:
        raise SumoSpecError(f"{LOADING_RATE_INPUT} must be >= 0, got {rate}")
    if rate == 0:
        return
    if not spec.loading_sites:
        raise SumoSpecError(f"{LOADING_RATE_INPUT} > 0 but the spec has no loading_sites")
    duration = float(scenario.inputs.get(LOADING_DURATION_INPUT, DEFAULT_LOADING_DURATION_S))
    if duration <= 0:
        raise SumoSpecError(f"{LOADING_DURATION_INPUT} must be positive, got {duration}")
    total_w = sum(site.weight for site in spec.loading_sites)
    ET.SubElement(root, "vType", id=LOADING_VTYPE, vClass=spec.blocker_vclass, length=_fmt(spec.blocker_length_m),
                  color=VTYPE_COLORS["loading_vehicle"])
    if spec.explicit_events:
        _explicit_vehicles(root, spec, LOADING_VTYPE, "loading", spec.loading_sites, rate, ((duration, 1.0),),
                           random.Random(f"{scenario.seed}-loading"))
        return
    for i, site in enumerate(spec.loading_sites):
        prob = rate * site.weight / total_w / 3600.0
        if prob > 1:
            raise SumoSpecError(f"loading rate {rate}/h is too high")
        edge, lane_idx = split_lane_id(site.lane)
        front = site.pos + spec.blocker_length_m
        ET.SubElement(root, "route", id=f"loading_route_{i}", edges=edge)
        flow = ET.SubElement(
            root, "flow", id=f"loading_{i}", type=LOADING_VTYPE, route=f"loading_route_{i}",
            begin=_fmt(spec.begin_s), end=_fmt(spec.end_s), probability=_fmt(prob),
            departLane=str(lane_idx), departPos=_fmt(front), departSpeed="0",
        )
        ET.SubElement(flow, "stop", lane=site.lane, startPos=_fmt(site.pos), endPos=_fmt(front),
                      duration=_fmt(duration), parking="false")


def write_config(spec: SumoCorridorSpec, routes: Path, additional: Path, tripinfo: Path, path: Path) -> Path:
    root = ET.Element("configuration")
    inp = ET.SubElement(root, "input")
    ET.SubElement(inp, "net-file", value=str(Path(spec.net_file).resolve()))
    route_files = [str(routes)] + [str(Path(p).resolve()) for p in spec.background_route_files]
    ET.SubElement(inp, "route-files", value=",".join(route_files))
    ET.SubElement(inp, "additional-files",
                  value=",".join([str(additional)] + [str(Path(p).resolve()) for p in spec.additional_files]))
    t = ET.SubElement(root, "time")
    ET.SubElement(t, "begin", value=_fmt(spec.begin_s))
    ET.SubElement(t, "end", value=_fmt(spec.end_s + spec.drain_s))
    out = ET.SubElement(root, "output")
    ET.SubElement(out, "tripinfo-output", value=str(tripinfo))
    return _write(root, path)


def write_inputs(spec: SumoCorridorSpec, scenario: Scenario, params: Mapping[str, float], run_dir: Path) -> Path:
    """Write all SUMO inputs for one run into ``run_dir``; return the .sumocfg path."""
    unknown = set(params) - SUPPORTED_PARAMS
    if unknown:
        raise SumoSpecError(f"unsupported SUMO parameters {sorted(unknown)}; supported: {sorted(SUPPORTED_PARAMS)}")
    if not Path(spec.net_file).is_file():
        raise SumoSpecError(f"SUMO network file not found: {spec.net_file}")
    # absolute: SUMO resolves relative paths in a .sumocfg against the config's own directory
    run_dir = Path(run_dir).absolute()
    routes = write_bus_routes(spec, scenario, params, run_dir / ROUTES_FILE)
    additional = write_additional(spec, scenario, params, run_dir / ADDITIONAL_FILE)
    return write_config(spec, routes, additional, run_dir / TRIPINFO_FILE, run_dir / CONFIG_FILE)
