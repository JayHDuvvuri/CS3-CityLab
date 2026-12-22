"""Corridors as the app shows them: blocks with street names, side-street
delivery spots, and a corridor-aligned coordinate frame.

The frame has ``along`` in the direction buses travel and ``across`` to the
right of it (the curb lane side), both in metres. The map and the replay are
both drawn from it.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Sequence

from citylab.adapters.sumo_inputs import SumoCorridorSpec
from citylab.data import load_corridor_dataset
from citylab.stress import TRAFFIC_PARAM, CurbChange, CurbSite

Point = tuple[float, float]

DATA_DIR = Path("data/ace_m2_m4")
BASE_MONTH = "2025-10"
CORRIDORS = {
    "M2_M4_5AV_SB": {"street": "5 Av", "direction": "southbound", "flip": True},
    "M2_M4_MADISON_NB": {"street": "Madison Av", "direction": "northbound", "flip": False},
}
VEHICLE_M = 6.5
MIN_BLOCK_M = 40.0
SIDE_FIRST_M = 20.0
SIDE_GAP_M = 12.0
MAP_HALF_WIDTH_M = 620.0


class CorridorError(ValueError):
    """The corridor cannot be loaded, or the request does not fit it."""


@dataclass(frozen=True)
class Frame:
    origin: Point
    ux: float
    uy: float

    @classmethod
    def between(cls, a: Point, b: Point) -> "Frame":
        d = math.dist(a, b)
        if d == 0:
            raise CorridorError("corridor start and end coincide")
        return cls(a, (b[0] - a[0]) / d, (b[1] - a[1]) / d)

    def to(self, p: Sequence[float]) -> Point:
        dx, dy = p[0] - self.origin[0], p[1] - self.origin[1]
        return (dx * self.ux + dy * self.uy, dx * self.uy - dy * self.ux)

    def heading(self, sumo_angle: float) -> float:
        """Degrees clockwise from the direction of travel, for a SUMO angle
        (clockwise from north)."""
        return (sumo_angle - math.degrees(math.atan2(self.ux, self.uy))) % 360.0


def short_street(name: str) -> str:
    """'East 70th Street' -> 'E 70 St'; other names get only the usual suffixes shortened."""
    m = re.fullmatch(r"(East|West) (\d+)(?:st|nd|rd|th) Street", name)
    if m:
        return f"{m.group(1)[0]} {m.group(2)} St"
    return re.sub(r"\bAvenue\b", "Av", re.sub(r"\bStreet\b", "St", name))


def crossing_name(names: Sequence[str]) -> str:
    """One label for the streets meeting the avenue at an intersection."""
    names = [n for n in names if n]
    nums: dict[str, set[str]] = {}
    for n in names:
        m = re.fullmatch(r"(East|West) (\d+)(?:st|nd|rd|th) Street", n)
        if m:
            nums.setdefault(m.group(2), set()).add(m.group(1)[0])
    if nums:
        num, sides = sorted(nums.items())[0]
        return f"{num} St" if len(sides) == 2 else f"{next(iter(sides))} {num} St"
    return short_street(sorted(names)[0]) if names else ""


@dataclass(frozen=True)
class SideStreet:
    lane: str
    name: str
    length: float
    has_traffic: bool
    """Whether the model runs cross traffic on it."""

    def spots(self) -> list[float]:
        """Positions (metres from the avenue) for delivery vehicles, nearest first."""
        out, pos = [], SIDE_FIRST_M
        while pos + VEHICLE_M <= self.length - 15.0:
            out.append(round(pos, 1))
            pos += SIDE_GAP_M
        return out


@dataclass(frozen=True)
class Block:
    """One city block. The network may split it into several edges; ``edge``
    is the longest one, where the delivery spot goes."""

    edge: str
    start: str
    end: str
    length: float
    stops: int
    side: SideStreet | None
    parts: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        a, b = self.start, self.end
        return f"{a.removesuffix(' St')} to {b}" if a.endswith(" St") and b.endswith(" St") else f"{a} to {b}"

    @property
    def blocked_reason(self) -> str:
        if self.stops:
            return "There is a bus stop on this block"
        if self.length < MIN_BLOCK_M:
            return "Too short for a delivery spot"
        return ""


def proposed_change(blocks: Sequence[Block], minutes: float) -> CurbChange:
    """One delivery spot in the curb lane, mid-block, on each chosen block."""
    sites = tuple(CurbSite(f"{b.edge}_0", round(b.length / 2 - VEHICLE_M / 2, 2)) for b in blocks)
    return CurbChange("Deliveries in the curb lane", ", ".join(b.label for b in blocks), sites, minutes * 60.0)


def side_street_change(all_blocks: Sequence[Block], chosen: Sequence[Block], minutes: float) -> tuple[CurbChange, list[dict]]:
    """The same number of spots, on side streets.

    Uses the side street at the far end of each chosen block. If none of them
    has one, uses the nearest side street on the corridor. Spots are shared
    out in turn, so the alternative can hold as many deliveries as the
    proposal wherever the streets are long enough.
    """
    streets: list[SideStreet] = []
    for b in chosen:
        if b.side and b.side not in streets:
            streets.append(b.side)
    if not streets:
        order = {b.edge: i for i, b in enumerate(all_blocks)}
        near = [(min(abs(i - order[c.edge]) for c in chosen), i) for i, b in enumerate(all_blocks) if b.side]
        if not near:
            raise CorridorError("no side street on this corridor can take deliveries")
        streets = [all_blocks[min(near)[1]].side]
    queues = [[(s, p) for p in s.spots()] for s in streets]
    spots: list[tuple[SideStreet, float]] = []
    while len(spots) < len(chosen) and any(queues):
        for q in queues:
            if q and len(spots) < len(chosen):
                spots.append(q.pop(0))
    if not spots:
        raise CorridorError("the side streets next to these blocks are too short for deliveries")
    used = [{"name": s.name, "lane": s.lane, "spots": [p for t, p in spots if t is s], "has_traffic": s.has_traffic}
            for s in streets if any(t is s for t, _ in spots)]
    change = CurbChange("Deliveries on side streets", ", ".join(u["name"] for u in used),
                        tuple(CurbSite(s.lane, p) for s, p in spots), minutes * 60.0)
    return change, used


@dataclass
class Corridor:
    id: str
    spec: SumoCorridorSpec
    frame: Frame
    blocks: list[Block]
    calibration: Mapping
    dataset: object
    lanes: dict[str, list[dict]] = field(repr=False)
    """Per edge: lanes as {"id", "shape" (frame coords), "width", "bus_only"}."""
    names: dict[str, str] = field(repr=False)
    centerlines: dict[str, list[Point]] = field(repr=False)

    def block(self, edge: str) -> Block:
        for b in self.blocks:
            if b.edge == edge:
                return b
        raise CorridorError(f"unknown block {edge!r}")

    @property
    def length_m(self) -> float:
        return max(p[0] for b in self.blocks for e in b.parts for p in self.centerlines[e])

    def inputs(self, period: str) -> dict:
        return self.dataset.inputs_for(BASE_MONTH, period)

    def traffic_options(self) -> list[dict]:
        """Traffic levels as factors on the calibrated level. ``share`` is the
        fraction of the NYC DOT counted volume that ends up on the street."""
        scale = float(self.calibration["params"].get(TRAFFIC_PARAM, 1.0))
        factors = [1.0, 2.0, round(1.0 / scale, 2)] if scale < 0.5 else [1.0]
        return [{"factor": f, "share": round(scale * f, 2)} for f in factors]

    def point(self, lane: str, pos: float) -> Point:
        """Frame position ``pos`` metres along a lane."""
        edge = lane.rpartition("_")[0]
        shape = next(ln["shape"] for ln in self.lanes[edge] if ln["id"] == lane)
        left = pos
        for p, q in zip(shape, shape[1:]):
            d = math.dist(p, q)
            if d >= left and d > 0:
                return (p[0] + (q[0] - p[0]) * left / d, p[1] + (q[1] - p[1]) * left / d)
            left -= d
        return shape[-1]

    def edges_between(self, lo: float, hi: float, across: tuple[float, float]) -> list[str]:
        from citylab.demo import edges_in_box

        return edges_in_box(self.centerlines, (lo, across[0], hi, across[1]))

    def payload(self) -> dict:
        """What the browser needs to draw the map and the controls."""
        def r(shape):
            return [[round(a, 1), round(b, 1)] for a, b in shape]

        route = set(self.spec.bus_route_edges)
        near = self.edges_between(-150.0, self.length_m + 250.0, (-MAP_HALF_WIDTH_M, MAP_HALF_WIDTH_M))
        meta = CORRIDORS[self.id]
        return {
            "id": self.id, **meta, "length_m": round(self.length_m),
            "blocks": [{"edge": b.edge, "label": b.label, "start": b.start, "end": b.end,
                        "shape": r([p for e in b.parts for p in self.centerlines[e]]), "stops": b.stops,
                        "blocked": b.blocked_reason,
                        "side": {"name": b.side.name, "lane": b.side.lane,
                                 "shape": r(self.centerlines[b.side.lane.rpartition("_")[0]])} if b.side else None}
                       for b in self.blocks],
            "streets": [{"name": self.names[e], "shape": r(self.centerlines[e]), "lanes": len(self.lanes[e])}
                        for e in near if e not in route],
            "stops": [r([self.point(s.lane, (s.start_pos + s.end_pos) / 2)])[0] for s in self.spec.bus_stops],
            "traffic": self.traffic_options(),
            "fit_error_mph": round(float(self.calibration["rmse_mph"]), 2),
        }


def _blocks(net, spec: SumoCorridorSpec) -> list[Block]:
    route = list(spec.bus_route_edges)
    crossed = {e for r in spec.cross_routes for e in r}
    stops: dict[str, int] = {}
    for s in spec.bus_stops:
        e = s.lane.rpartition("_")[0]
        stops[e] = stops.get(e, 0) + 1

    def crossing(node, own):
        return crossing_name(sorted({e.getName() for e in node.getIncoming() + node.getOutgoing()
                                     if e.getName() and e.getName() != own}))

    edges = [net.getEdge(e) for e in route]
    ends = [crossing(e.getToNode(), e.getName()) for e in edges]
    start = crossing(edges[0].getFromNode(), edges[0].getName()) or "Start"
    out, parts = [], []
    for e, end in zip(edges, ends):
        parts.append(e)
        if not end and e is not edges[-1]:
            continue  # mid-block split, or an intersection with no named street
        longest = max(parts, key=lambda p: p.getLength())
        side = next((s for s in (_side_street(e, o, route, crossed) for o in e.getToNode().getOutgoing()) if s), None)
        out.append(Block(longest.getID(), start, end or "End", longest.getLength(),
                         sum(stops.get(p.getID(), 0) for p in parts), side, tuple(p.getID() for p in parts)))
        start, parts = end, []
    return out


def _side_street(edge, o, route, crossed) -> SideStreet | None:
    """``o`` as a place for deliveries, if it is a cross street with a curb."""
    name = o.getName() or ""
    # Central Park transverse roads have no curb to stop at
    if (o.getID() in route or name == edge.getName() or not o.allows("passenger")
            or o.getLength() < MIN_BLOCK_M or "Transverse" in name):
        return None
    s = SideStreet(f"{o.getID()}_0", short_street(name), o.getLength(), o.getID() in crossed)
    return s if s.spots() else None


def load_corridor(corridor_id: str, root: Path = Path(".")) -> Corridor:
    if corridor_id not in CORRIDORS:
        raise CorridorError(f"unknown corridor {corridor_id!r}")
    import sumolib

    cal_path = root / "results" / f"ace_rediscovery_{corridor_id}.json"
    ds = load_corridor_dataset(root / DATA_DIR, corridor_id)
    spec = SumoCorridorSpec.from_json(ds.corridor.sumo_config)
    if not spec.net_file.is_file():
        raise CorridorError(f"The street network {spec.net_file} is missing. "
                            "Build it with: .venv/bin/python scripts/sumo/build_segments.py")
    if not cal_path.is_file():
        raise CorridorError(f"The calibration {cal_path} is missing. "
                            "Create it with: scripts/run_m2_m4_segments.sh M2_M4_5AV_SB M2_M4_MADISON_NB")
    net = sumolib.net.readNet(str(spec.net_file))
    route = spec.bus_route_edges
    frame = Frame.between(net.getEdge(route[0]).getShape()[0], net.getEdge(route[-1]).getShape()[-1])
    lanes, names, centers = {}, {}, {}
    for e in net.getEdges():
        if e.getFunction() == "internal":
            continue
        eid = e.getID()
        lanes[eid] = [{"id": ln.getID(), "shape": [frame.to(p) for p in ln.getShape()], "width": ln.getWidth(),
                       "bus_only": ln.allows("bus") and not ln.allows("passenger")} for ln in e.getLanes()]
        names[eid] = short_street(e.getName() or "")
        centers[eid] = [frame.to(p) for p in e.getShape()]
    return Corridor(corridor_id, spec, frame, _blocks(net, spec),
                    json.loads(cal_path.read_text())["calibration"], ds, lanes, names, centers)
