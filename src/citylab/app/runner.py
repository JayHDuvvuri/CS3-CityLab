"""Runs one app test: a replay of three simulations, then the stress sweep.

A test asks: if deliveries may stop in the curb lane on these blocks, do buses
stay reliable at this many deliveries an hour, where is the limit, and does
moving the deliveries to side streets avoid it?
"""

from __future__ import annotations

import gzip
import json
import os
import re
import subprocess
import tempfile
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Mapping, Sequence

from citylab.adapters.base import SimulatorAdapter
from citylab.adapters.sumo import SumoAdapter
from citylab.app.corridors import Corridor, CorridorError, proposed_change, side_street_change
from citylab.calibration import params_for
from citylab.demo import bus_passages, demo_params, fcd_command, load_fcd, write_demo_runs
from citylab.scenario import LOADING_RATE_INPUT, Scenario
from citylab.stress import ReliabilityCriterion, Threshold, bootstrap_ranges, explain, find_thresholds, rows_as_dicts, stress_sweep

PRECISION = {
    "quick": {"levels": (12, 24, 48, 96, 144), "seeds": 4},
    "full": {"levels": (6, 12, 24, 36, 48, 72, 96, 144), "seeds": 12},
}
MAX_LEVEL = 144
MAX_UNFINISHED = 0.05
"""Share of bus trips that may fail to finish before buses count as unreliable.
Unfinished trips are missing from the speed averages, so a jammed street could
otherwise look fine."""
REPLAY_T0, REPLAY_T1, REPLAY_STEP = 900, 2700, 2
REPLAY_MARGIN_M = 70.0
REPLAY_ACROSS_M = (-70.0, 70.0)
VEHICLE_TYPES = ("bus", "loading_vehicle", "bus_lane_blocker", "background")
WORKERS = max(1, min(10, (os.cpu_count() or 2) - 1))


class Cancelled(Exception):
    pass


@dataclass(frozen=True)
class Request:
    corridor: str
    blocks: tuple[str, ...]
    level: int
    minutes: int
    period: str
    traffic: float
    precision: str

    @classmethod
    def parse(cls, raw: Mapping, corridor: Corridor) -> "Request":
        """Validate a browser request. Messages are shown to the user."""
        def whole(key, lo, hi, what):
            v = raw.get(key)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or not lo <= v <= hi or v != int(v):
                raise CorridorError(f"{what} must be a whole number from {lo} to {hi}.")
            return int(v)

        wanted = raw.get("blocks")
        if not isinstance(wanted, list) or not all(isinstance(b, str) for b in wanted):
            raise CorridorError("Choose blocks on the map.")
        if not wanted:
            raise CorridorError("Choose at least one block on the map.")
        for e in set(wanted):
            b = corridor.block(e)
            if b.blocked_reason:
                raise CorridorError(f"{b.label} can\u2019t be used: {b.blocked_reason[0].lower()}{b.blocked_reason[1:]}.")
        blocks = tuple(b.edge for b in corridor.blocks if b.edge in set(wanted))  # street order
        if raw.get("period") not in ("peak", "off_peak"):
            raise CorridorError("Time of day must be peak or off_peak.")
        if raw.get("traffic") not in [t["factor"] for t in corridor.traffic_options()]:
            raise CorridorError("Unknown traffic level.")
        if raw.get("precision") not in PRECISION:
            raise CorridorError("Precision must be quick or full.")
        return cls(corridor.id, blocks, whole("level", 1, MAX_LEVEL, "Deliveries an hour"),
                   whole("minutes", 2, 30, "Minutes per delivery"), raw["period"], float(raw["traffic"]), raw["precision"])

    @property
    def levels(self) -> tuple[int, ...]:
        return tuple(sorted({*PRECISION[self.precision]["levels"], self.level}))

    @property
    def n_runs(self) -> int:
        """Simulations in the sweep. The no-delivery baseline is shared."""
        return PRECISION[self.precision]["seeds"] * (1 + 2 * len(self.levels))


class SweepAdapter(SimulatorAdapter):
    """Counts finished runs, stops on cancel, and runs the no-delivery
    baseline once instead of once per alternative."""

    name = "sweep"

    def __init__(self, inner: SimulatorAdapter, on_run: Callable[[], None], cancel: threading.Event,
                 baseline: dict | None = None):
        self.inner, self.on_run, self.cancel = inner, on_run, cancel
        self.baseline = {} if baseline is None else baseline

    def is_available(self) -> bool:
        return self.inner.is_available()

    def apply_curb_change(self, change) -> "SweepAdapter":
        return SweepAdapter(self.inner.apply_curb_change(change), self.on_run, self.cancel, self.baseline)

    def run(self, scenario: Scenario, params):
        if self.cancel.is_set():
            raise Cancelled
        key = scenario.seed if scenario.inputs.get(LOADING_RATE_INPUT) == 0 else None
        if key is not None and key in self.baseline:
            return self.baseline[key]
        result = self.inner.run(scenario, params)
        if key is not None:
            self.baseline[key] = result
        self.on_run()
        return result


# ---------------------------------------------------------------- replay
def pack_replay(frames: Mapping[float, Sequence], corridor: Corridor, lo: float, hi: float) -> dict:
    """Frames as flat integer lists [vehicle, along dm, across dm, heading deg, ...]."""
    index: dict[str, int] = {}
    types: list[int] = []
    out = []
    for t in sorted(frames):
        row: list[int] = []
        for x, y, angle, typ, _speed, vid in frames[t]:
            along, across = corridor.frame.to((x, y))
            if typ not in VEHICLE_TYPES or not (lo - 20 <= along <= hi + 20):
                continue
            if vid not in index:
                index[vid] = len(types)
                types.append(VEHICLE_TYPES.index(typ))
            row += [index[vid], round(along * 10), round(across * 10), round(corridor.frame.heading(angle)) % 360]
        out.append(row)

    def inside(x, y):
        along, across = corridor.frame.to((x, y))
        return lo <= along <= hi and abs(across) <= 25

    return {"types": types, "frames": out,
            "passages": [[a, b] for a, b in sorted(bus_passages(frames, inside, REPLAY_STEP), key=lambda p: p[1])]}


def replay(corridor: Corridor, req: Request, change, alt, params, inputs, work: Path, cancel: threading.Event) -> dict:
    """Run today, proposal and alternative once each with the same seed."""
    pts = [corridor.point(s.location, s.pos) for s in change.sites]
    extra = [corridor.point(s.location, s.pos)[0] for s in alt.sites]
    lo = max(-10.0, min([p[0] for p in pts] + extra) - REPLAY_MARGIN_M)
    hi = min(corridor.length_m + 10, max([p[0] for p in pts] + extra) + REPLAY_MARGIN_M)
    edges = corridor.edges_between(lo, hi, REPLAY_ACROSS_M)
    edges_file = work / "edges.txt"
    edges_file.write_text("\n".join(edges) + "\n")
    runs = write_demo_runs(SumoAdapter(spec=corridor.spec), inputs, params, change, alt, req.level, 0, work, corridor.id)
    procs = []
    for r in runs:
        cmd = fcd_command(r, edges_file, 0) + ["--fcd-output.attributes", "x,y,angle,type,speed",
                                               "--device.fcd.begin", str(REPLAY_T0), "--end", str(REPLAY_T1 + 1)]
        cmd[cmd.index("--device.fcd.period") + 1] = str(REPLAY_STEP)
        with open(r.run_dir / "sumo.log", "w") as log:
            procs.append(subprocess.Popen(cmd, stdout=log, stderr=log))
    try:
        while any(p.poll() is None for p in procs):
            if cancel.is_set():
                raise Cancelled
            time.sleep(0.1)
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
                p.wait()
    out = {}
    for name, r, p in zip(("today", "curb", "side"), runs, procs):
        if p.returncode:
            raise RuntimeError(f"SUMO failed: {(r.run_dir / 'sumo.log').read_text()[-500:]}")
        out[name] = pack_replay(load_fcd(r.run_dir / "fcd.xml", REPLAY_T0, REPLAY_T1, REPLAY_STEP), corridor, lo, hi)

    def rnd(shape):
        return [[round(a, 1), round(b, 1)] for a, b in shape]

    lanes = [{"shape": rnd(ln["shape"]), "width": round(ln["width"], 1), "bus_only": ln["bus_only"],
              "avenue": e in corridor.spec.bus_route_edges} for e in edges for ln in corridor.lanes[e]]
    return {
        "t0": REPLAY_T0, "t1": REPLAY_T1, "step": REPLAY_STEP, "lo": round(lo, 1), "hi": round(hi, 1),
        "types": VEHICLE_TYPES, "lanes": lanes, "runs": out,
        "streets": [{"name": b.end, "along": round(corridor.centerlines[b.parts[-1]][-1][0], 1)} for b in corridor.blocks
                    if lo <= corridor.centerlines[b.parts[-1]][-1][0] <= hi],
        "spots": {"curb": rnd(pts), "side": rnd(corridor.point(s.location, s.pos) for s in alt.sites)},
    }


# ---------------------------------------------------------------- results
def _pct(new: float, old: float) -> float:
    return 100.0 * (new - old) / old


def summarise(corridor: Corridor, req: Request, rows: Mapping[str, Sequence], change, alt, side_streets,
              criterion: ReliabilityCriterion = ReliabilityCriterion()) -> dict:
    """The answer in numbers: conditions at the requested level, and limits."""
    miles = corridor.length_m / 1609.344
    out: dict = {"options": {}, "limits": {"speed_drop_pct": criterion.max_mean_speed_drop_pct,
                                           "slow_trip_rise_pct": criterion.max_p90_time_increase_pct}}

    def describe(row, base, sites):
        return {"trip_s": round(miles / row.mean_speed_mph * 3600), "slow_trip_s": round(row.p90_time_per_mile_s * miles),
                "speed_mph": round(row.mean_speed_mph, 2), "speed_se_mph": row.speed_se_mph,
                "speed_change_pct": round(_pct(row.mean_speed_mph, base.mean_speed_mph), 1),
                "slow_trip_change_pct": round(_pct(row.p90_time_per_mile_s, base.p90_time_per_mile_s), 1),
                "served_per_h": None if row.deliveries_served_per_h is None else round(row.deliveries_served_per_h, 1),
                "trips": row.n_trips, "trips_missing": max(0, base.n_trips - row.n_trips), "spots": sites}

    for name, ch in (("curb", change), ("side", alt)):
        rs = sorted(rows[name], key=lambda r: r.level)
        base = rs[0]
        at = next(r for r in rs if r.level == req.level)
        (th,) = find_thresholds(rs, criterion)
        spread = bootstrap_ranges(rs, criterion)
        why = explain(rs, Threshold(th.traffic_factor, float(req.level), float(req.level), ()), ch)
        labels = {e: b.label for b in corridor.blocks for e in b.parts}
        lost: dict[str, float] = {}
        for d in why.get("deltas") or []:
            lost[labels[d["edge"]]] = lost.get(labels[d["edge"]], 0.0) + d["bus_time_loss_per_trip_s"]
        d = describe(at, base, len(ch.sites))
        stuck = d["trips_missing"] > MAX_UNFINISHED * base.n_trips
        d.update({
            "stuck": stuck,
            "breaks_here": (stuck or -d["speed_change_pct"] > criterion.max_mean_speed_drop_pct
                            or d["slow_trip_change_pct"] > criterion.max_p90_time_increase_pct),
            "limit": None if th.level is None else round(th.level),
            "limit_range": [None if x is None else round(x) for x in spread["threshold"]],
            "share_breaking": round(spread["share_breaking"], 2),
            "capacity_per_h": round(len(ch.sites) * 3600 / ch.duration_s),
            "lane_changes": [base.bus_lane_changes_per_trip, at.bus_lane_changes_per_trip],
            "lost_by_block": sorted(([k, round(v, 1)] for k, v in lost.items() if v >= 1), key=lambda x: -x[1])[:6],
            "curve": [{"level": r.level, "served": r.deliveries_served_per_h,
                       "speed": round(_pct(r.mean_speed_mph, base.mean_speed_mph), 2),
                       "slow_trip": round(_pct(r.p90_time_per_mile_s, base.p90_time_per_mile_s), 2),
                       "speed_range": [round(x, 2) for x in spread["speed"][r.level]],
                       "slow_trip_range": [round(x, 2) for x in spread["p90"][r.level]]} for r in rs],
        })
        out["options"][name] = d
        out["options"]["today"] = describe(base, base, 0)
    out["side_streets"] = side_streets
    out["trip_miles"] = round(miles, 2)
    out["max_level"] = max(req.levels)
    out["headline"], out["alternative"] = headline(req, out)
    return out


def headline(req: Request, s: Mapping) -> tuple[str, str]:
    """The result as one sentence for the proposal and one for the alternative."""
    c, a = s["options"]["curb"], s["options"]["side"]
    if c.get("stuck"):
        first = (f"At {req.level} deliveries an hour, buses get stuck: {c['trips_missing']} of "
                 f"{c['trips'] + c['trips_missing']} trips did not finish.")
    elif c["breaks_here"]:
        first = f"At {req.level} deliveries an hour, buses become unreliable."
        if c["limit"] is not None and c["limit"] < req.level:
            first += f" They hold up to about {c['limit']}."
    elif c["limit"] is not None and c["limit"] > req.level:
        first = f"Buses cope with {req.level} deliveries an hour. They become unreliable at about {c['limit']}."
    elif c["limit"] is not None:
        first = (f"Too close to call at {req.level} deliveries an hour: some lower levels fail and this one passes. "
                 "Run the full test.")
    else:
        first = f"Buses cope with {req.level} deliveries an hour, and with every level tested up to {s['max_level']}."
    lo, hi = c.get("limit_range") or (None, None)
    if not c.get("stuck") and lo is not None and lo <= req.level and (hi is None or hi >= req.level):
        first += (f" It\u2019s close, though: the limit could be {lo} or more." if hi is None
                  else f" It\u2019s close, though: the limit is likely between {lo} and {hi}.")
    streets = " and ".join(u["name"] for u in s["side_streets"]) if len(s["side_streets"]) <= 2 else "side streets"
    if a["breaks_here"]:
        second = f"Moving the deliveries to {streets} does not fix it: buses are still unreliable."
    elif c["breaks_here"]:
        second = f"Moving the deliveries to {streets} keeps buses reliable at this level."
    else:
        second = f"Moving the deliveries to {streets} also keeps buses reliable at this level."
    served_c, served_a = c["served_per_h"], a["served_per_h"]
    if served_c and served_a is not None and served_a < 0.8 * served_c:
        second += f" But fewer trucks get a spot there: {served_a:.0f} an hour instead of {served_c:.0f}."
    return first, second


# ---------------------------------------------------------------- jobs
def run_test(corridor: Corridor, req: Request, update: Callable[..., None], cancel: threading.Event) -> tuple[dict, dict]:
    chosen = [corridor.block(e) for e in req.blocks]
    change = proposed_change(chosen, req.minutes)
    alt, side_streets = side_street_change(corridor.blocks, chosen, req.minutes)
    params = params_for(corridor.calibration["params"], req.period)
    inputs = corridor.inputs(req.period)
    update(stage="replay", done=0, total=req.n_runs)
    with tempfile.TemporaryDirectory(prefix="citylab_app_") as tmp:
        rep = replay(corridor, req, change, alt, demo_params(params, req.traffic), inputs, Path(tmp), cancel)
    update(stage="sweep", replay=rep)
    lock, done = threading.Lock(), [0]

    def on_run():
        with lock:
            done[0] += 1
            update(done=done[0])

    adapter = SweepAdapter(SumoAdapter(spec=corridor.spec, diagnostics=True), on_run, cancel)
    scenario = Scenario(corridor.id, "app", inputs)
    kw = dict(levels=req.levels, traffic_factors=(req.traffic,), workers=WORKERS,
              seeds=range(PRECISION[req.precision]["seeds"]))
    rows = {"curb": stress_sweep(adapter, scenario, params, change, **kw),
            "side": stress_sweep(adapter, scenario, params, alt, **kw)}
    summary = summarise(corridor, req, rows, change, alt, side_streets)
    summary["rows"] = {k: rows_as_dicts(v) for k, v in rows.items()}
    return summary, rep


ID_RE = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{4}")


class TestStore:
    """Queue of tests, run one at a time, with finished ones saved to disk."""

    __test__ = False  # not a pytest class

    def __init__(self, folder: Path, get_corridor: Callable[[str], Corridor], run=run_test):
        self.folder, self.get_corridor, self._run = Path(folder), get_corridor, run
        self.lock = threading.RLock()
        self.live: dict[str, dict] = {}
        self.cancels: dict[str, threading.Event] = {}
        self.replays: dict[str, bytes] = {}
        self.pool = ThreadPoolExecutor(max_workers=1)

    def submit(self, raw: Mapping) -> str:
        corridor = self.get_corridor(str(raw.get("corridor")))
        req = Request.parse(raw, corridor)
        tid = time.strftime("%Y%m%d-%H%M%S-") + os.urandom(2).hex()
        with self.lock:
            self.live[tid] = {"id": tid, "status": "queued", "request": asdict(req), "done": 0, "total": req.n_runs,
                              "stage": "queued", "has_replay": False,
                              "created": time.strftime("%Y-%m-%d %H:%M"),
                              "block_labels": [corridor.block(e).label for e in req.blocks]}
            self.cancels[tid] = threading.Event()
        self.pool.submit(self._work, tid, corridor, req)
        return tid

    def _work(self, tid: str, corridor: Corridor, req: Request) -> None:
        cancel = self.cancels[tid]

        def update(replay=None, **kw):
            with self.lock:
                if replay is not None:
                    self.replays[tid] = _gz(replay)
                    self.live[tid]["has_replay"] = True
                self.live[tid].update(kw)

        try:
            if cancel.is_set():
                raise Cancelled
            update(status="running", started=time.time())
            result, _ = self._run(corridor, req, update, cancel)
            if cancel.is_set():
                raise Cancelled
            update(status="done", result=result, finished=time.time())
            self._save(tid)
        except Cancelled:
            update(status="cancelled")
        except Exception as exc:  # shown in the browser; the traceback goes to the terminal
            traceback.print_exc()
            update(status="failed", error=str(exc)[:600])

    def _save(self, tid: str) -> None:
        with self.lock:
            d = self.folder / tid
            d.mkdir(parents=True, exist_ok=True)
            if tid in self.replays:
                (d / "replay.json.gz").write_bytes(self.replays[tid])
            tmp = d / "test.json.tmp"
            tmp.write_text(json.dumps(self.live[tid], allow_nan=False, default=list))
            tmp.replace(d / "test.json")
            del self.live[tid]
            self.replays.pop(tid, None)

    def get(self, tid: str) -> dict | None:
        if not ID_RE.fullmatch(tid):
            return None
        with self.lock:
            if tid in self.live:
                out = dict(self.live[tid])
                if out["status"] == "running":
                    out["elapsed"] = round(time.time() - out["started"], 1)
                return out
            try:
                return json.loads((self.folder / tid / "test.json").read_text())
            except (OSError, json.JSONDecodeError):
                return None

    def replay(self, tid: str) -> bytes | None:
        """Gzipped replay JSON."""
        if not ID_RE.fullmatch(tid):
            return None
        with self.lock:
            if tid in self.replays:
                return self.replays[tid]
            try:
                return (self.folder / tid / "replay.json.gz").read_bytes()
            except OSError:
                return None

    def cancel(self, tid: str) -> bool:
        with self.lock:
            if tid not in self.live or self.live[tid]["status"] not in ("queued", "running"):
                return False
            self.cancels[tid].set()
            return True

    def list(self, limit: int = 20) -> list[dict]:
        """Unfinished tests, then saved ones, newest first."""
        with self.lock:
            ids = {t for t, v in self.live.items() if v["status"] in ("queued", "running")}
            if self.folder.is_dir():
                ids |= {p.name for p in self.folder.iterdir() if ID_RE.fullmatch(p.name)}
            out = []
            for tid in sorted(ids, reverse=True)[:limit]:
                t = self.get(tid)
                if t:
                    out.append({k: t.get(k) for k in ("id", "status", "request", "created", "block_labels")}
                               | {"headline": (t.get("result") or {}).get("headline", "")})
            return out

    def shutdown(self) -> None:
        for c in self.cancels.values():
            c.set()
        self.pool.shutdown(wait=True, cancel_futures=True)


def _gz(obj) -> bytes:
    return gzip.compress(json.dumps(obj, separators=(",", ":"), allow_nan=False).encode(), 5)
