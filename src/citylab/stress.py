"""Stress-test a proposed curb or loading change on a calibrated corridor.

Given a corridor model (an adapter calibrated by the ACE rediscovery test), a
base scenario, and a proposed change, this module:

1. sweeps how heavily the change is used (vehicle arrivals per hour at the
   proposed sites) at one or more general traffic levels;
2. measures bus speed and reliability at each level, pooling the trips of
   several seeds;
3. finds the level at which reliability breaks under an explicit criterion,
   interpolating between the last passing and first failing level;
4. explains the break from simulator diagnostics (where bus delay grows,
   whether buses switch lanes, whether general traffic queues next to the
   site), as structured numbers plus template sentences;
5. reruns the same sweep with a candidate fix and compares thresholds.

No step depends on a language model. A language model may rephrase the
structured explanation for a reader; the numbers come from here.
"""

from __future__ import annotations

import math
import random
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, replace
from statistics import fmean
from typing import Mapping, Sequence

from citylab.adapters.base import SimulatorAdapter
from citylab.scenario import LOADING_DURATION_INPUT, LOADING_RATE_INPUT, Scenario, SimulationResult

MPS_TO_MPH = 3600.0 / 1609.344
TRAFFIC_PARAM = "background_scale"


@dataclass(frozen=True)
class CurbSite:
    """One place where the change puts vehicles at the curb.

    ``location`` and ``pos`` are in the simulator's network terms (for SUMO: a
    lane id and metres from the lane start).
    """

    location: str
    pos: float
    weight: float = 1.0


@dataclass(frozen=True)
class CurbChange:
    name: str
    description: str
    sites: tuple[CurbSite, ...]
    duration_s: float = 600.0

    @classmethod
    def from_dict(cls, d: Mapping) -> "CurbChange":
        return cls(
            name=d["name"],
            description=d.get("description", ""),
            sites=tuple(CurbSite(s["location"], float(s["pos"]), float(s.get("weight", 1.0))) for s in d["sites"]),
            duration_s=float(d.get("duration_s", 600.0)),
        )


@dataclass(frozen=True)
class ReliabilityCriterion:
    """Reliability breaks when either limit is exceeded relative to the
    no-change baseline at the same traffic level."""

    max_mean_speed_drop_pct: float = 10.0
    max_p90_time_increase_pct: float = 20.0


@dataclass(frozen=True)
class StressRow:
    traffic_factor: float
    level: float
    """Vehicle arrivals per hour at the proposed sites."""
    n_trips: int
    mean_speed_mph: float
    p90_time_per_mile_s: float
    buffer_index: float
    """(95th percentile - mean) / mean of bus travel time per mile."""
    bus_lane_changes_per_trip: float | None = None
    speed_se_mph: float | None = None
    """Standard error of mean bus speed across seeds (None with one seed)."""
    diagnostics: Mapping = field(default_factory=dict, repr=False)
    deliveries_served_per_h: float | None = None
    """Vehicles per hour that actually got a spot; below ``level`` when the
    sites are full (None if the adapter does not report it)."""
    seed_results: tuple[SimulationResult, ...] = field(default=(), repr=False)
    """The pooled runs in seed order, kept for :func:`bootstrap_ranges`."""


def _pct(values: Sequence[float], q: float) -> float:
    v = sorted(values)
    if not v:
        return float("nan")
    k = (len(v) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def reliability_metrics(results: Sequence[SimulationResult]) -> dict:
    """Pool the bus trips of several runs: distance-weighted mean speed,
    90th percentile and buffer index of travel time per mile."""
    durs, lens = [], []
    for r in results:
        durs.extend(r.metadata.get("trip_durations_s", ()))
        lens.extend(r.metadata.get("trip_lengths_m", ()))
    if not durs:
        raise ValueError("results carry no per-trip data (trip_durations_s)")
    per_mile = [d / (m / 1609.344) for d, m in zip(durs, lens)]
    mean_pm = fmean(per_mile)
    return {
        "n_trips": len(durs),
        "mean_speed_mph": sum(lens) / sum(durs) * MPS_TO_MPH,
        "p90_time_per_mile_s": _pct(per_mile, 0.90),
        "buffer_index": (_pct(per_mile, 0.95) - mean_pm) / mean_pm,
    }


def _merge_diagnostics(results: Sequence[SimulationResult]) -> dict:
    diags = [r.metadata.get("diagnostics") for r in results if r.metadata.get("diagnostics")]
    if not diags:
        return {}
    edges: dict[str, dict] = {}
    for d in diags:
        for eid, vals in d["edges"].items():
            acc = edges.setdefault(eid, {})
            for k, v in vals.items():
                acc[k] = acc.get(k, 0.0) + v / len(diags)
    return {"edges": edges, "n_runs": len(diags), "bus_lane_changes": fmean(d["bus_lane_changes"] for d in diags),
            "route_edges": diags[0]["route_edges"], "loading_edges": diags[0]["loading_edges"]}


def stress_sweep(
    adapter: SimulatorAdapter,
    scenario: Scenario,
    params: Mapping[str, float],
    change: CurbChange,
    levels: Sequence[float],
    traffic_factors: Sequence[float] = (1.0,),
    seeds: Sequence[int] = (0, 1, 2, 3, 4),
    workers: int = 1,
) -> list[StressRow]:
    """Run the change at each use level and traffic factor; level 0 is the baseline.

    ``traffic_factors`` multiply the calibrated ``background_scale`` parameter.
    """
    if 0 not in levels:
        levels = (0.0, *levels)
    changed = adapter.apply_curb_change(change)
    jobs = []
    for tf in traffic_factors:
        p = dict(params)
        if TRAFFIC_PARAM in p:
            p[TRAFFIC_PARAM] = p[TRAFFIC_PARAM] * tf
        elif tf != 1.0:
            p[TRAFFIC_PARAM] = tf
        for lv in levels:
            inputs = {**scenario.inputs, LOADING_RATE_INPUT: float(lv), LOADING_DURATION_INPUT: change.duration_s}
            for s in seeds:
                jobs.append(((tf, lv), Scenario(scenario.corridor_id, f"stress:{change.name}:{tf}:{lv}", inputs, s), p))

    def run(job):
        key, sc, p = job
        return key, changed.run(sc, p)

    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            out = list(pool.map(run, jobs))
    else:
        out = [run(j) for j in jobs]
    grouped: dict[tuple, list[SimulationResult]] = {}
    for key, res in out:
        grouped.setdefault(key, []).append(res)
    rows = []
    for (tf, lv), res in sorted(grouped.items()):
        m = reliability_metrics(res)
        diag = _merge_diagnostics(res)
        lc = diag["bus_lane_changes"] * len(res) / m["n_trips"] if diag else None
        per_seed = [r.mean_bus_speed_mph for r in res]
        se = (math.sqrt(sum((x - fmean(per_seed)) ** 2 for x in per_seed) / (len(per_seed) - 1) / len(per_seed))
              if len(per_seed) > 1 else None)
        served = [r.metadata["deliveries_served_per_h"] for r in res if "deliveries_served_per_h" in r.metadata]
        rows.append(StressRow(tf, float(lv), m["n_trips"], m["mean_speed_mph"], m["p90_time_per_mile_s"],
                              m["buffer_index"], lc, se, diag, fmean(served) if served else None, tuple(res)))
    return rows


def breaks(row: StressRow, base: StressRow, criterion: ReliabilityCriterion) -> list[str]:
    """Which limits ``row`` exceeds relative to ``base`` (empty if none)."""
    out = []
    drop = 100.0 * (base.mean_speed_mph - row.mean_speed_mph) / base.mean_speed_mph
    rise = 100.0 * (row.p90_time_per_mile_s - base.p90_time_per_mile_s) / base.p90_time_per_mile_s
    if drop > criterion.max_mean_speed_drop_pct:
        out.append(f"mean bus speed {drop:.1f}% below baseline (limit {criterion.max_mean_speed_drop_pct:g}%)")
    if rise > criterion.max_p90_time_increase_pct:
        out.append(f"90th percentile travel time per mile {rise:.1f}% above baseline "
                   f"(limit {criterion.max_p90_time_increase_pct:g}%)")
    return out


def _margin(row: StressRow, base: StressRow, c: ReliabilityCriterion) -> float:
    """Largest fraction of a limit used (1.0 = at the limit)."""
    drop = (base.mean_speed_mph - row.mean_speed_mph) / base.mean_speed_mph * 100 / c.max_mean_speed_drop_pct
    rise = (row.p90_time_per_mile_s - base.p90_time_per_mile_s) / base.p90_time_per_mile_s * 100 / c.max_p90_time_increase_pct
    return max(drop, rise)


@dataclass(frozen=True)
class Threshold:
    traffic_factor: float
    level: float | None
    """Interpolated use level (arrivals/hour) at which reliability breaks;
    None if it does not break within the swept levels."""
    first_failing_level: float | None
    reasons: tuple[str, ...]


def find_thresholds(rows: Sequence[StressRow], criterion: ReliabilityCriterion = ReliabilityCriterion()) -> list[Threshold]:
    out = []
    for tf in sorted({r.traffic_factor for r in rows}):
        rs = sorted((r for r in rows if r.traffic_factor == tf), key=lambda r: r.level)
        base = rs[0]
        prev = base
        found = None
        for r in rs[1:]:
            why = breaks(r, base, criterion)
            if why:
                m0, m1 = _margin(prev, base, criterion), _margin(r, base, criterion)
                t = 1.0 if m1 == m0 else min(1.0, max(0.0, (1.0 - m0) / (m1 - m0)))
                found = Threshold(tf, prev.level + t * (r.level - prev.level), r.level, tuple(why))
                break
            prev = r
        out.append(found or Threshold(tf, None, None, ()))
    return out


def bootstrap_ranges(rows: Sequence[StressRow], criterion: ReliabilityCriterion = ReliabilityCriterion(),
                     n: int = 400, coverage: float = 0.9) -> dict:
    """How far one traffic level's results could move with other random runs.

    Resamples whole seeds, using the same draw at every level because levels
    share their random events. Returns, per level, ``coverage`` ranges of the
    percentage change in mean speed and p90 time, and for the threshold the
    range and the share of resamples in which reliability breaks. A range end
    of None means no break within the levels tested. With few seeds the
    ranges are rough and tend to be too narrow.
    """
    rs = sorted(rows, key=lambda r: r.level)
    k = len(rs[0].seed_results)
    if k < 2 or any(len(r.seed_results) != k for r in rs):
        raise ValueError("bootstrap needs at least two runs, and the same seeds at every level")
    rng = random.Random(0)
    speed: dict[float, list[float]] = {r.level: [] for r in rs}
    p90: dict[float, list[float]] = {r.level: [] for r in rs}
    limits: list[float] = []
    for _ in range(n):
        pick = [rng.randrange(k) for _ in range(k)]
        new = []
        for r in rs:
            m = reliability_metrics([r.seed_results[i] for i in pick])
            new.append(replace(r, mean_speed_mph=m["mean_speed_mph"], p90_time_per_mile_s=m["p90_time_per_mile_s"]))
        for r in new:
            speed[r.level].append(100.0 * (r.mean_speed_mph / new[0].mean_speed_mph - 1.0))
            p90[r.level].append(100.0 * (r.p90_time_per_mile_s / new[0].p90_time_per_mile_s - 1.0))
        (th,) = find_thresholds(new, criterion)
        limits.append(math.inf if th.level is None else th.level)
    lo, hi = (1 - coverage) / 2, (1 + coverage) / 2
    limits.sort()  # nearest rank: "no break" cannot be interpolated
    ends = [limits[round(q * (n - 1))] for q in (lo, hi)]
    return {
        "speed": {lv: (_pct(v, lo), _pct(v, hi)) for lv, v in speed.items()},
        "p90": {lv: (_pct(v, lo), _pct(v, hi)) for lv, v in p90.items()},
        "threshold": tuple(None if math.isinf(x) else x for x in ends),
        "share_breaking": sum(x < math.inf for x in limits) / n,
    }


def explain(rows: Sequence[StressRow], threshold: Threshold, change: CurbChange) -> dict:
    """Causal chain at the first failing level, compared with the baseline.

    Returns structured deltas and template sentences. Needs rows produced by
    an adapter with diagnostics enabled.
    """
    rs = {r.level: r for r in rows if r.traffic_factor == threshold.traffic_factor}
    broke = threshold.first_failing_level is not None
    at_level = threshold.first_failing_level if broke else max(rs)
    base, bad = rs[0.0], rs[at_level]
    if not base.diagnostics or not bad.diagnostics:
        return {"summary": "Diagnostics were not collected; rerun with diagnostics enabled.", "chain": [], "deltas": {}}
    route = bad.diagnostics["route_edges"]
    load_edges = set(bad.diagnostics["loading_edges"])
    idx = {e: i for i, e in enumerate(route)}
    site_idx = sorted(idx[e] for e in load_edges if e in idx)

    def where(eid: str) -> str:
        if eid not in idx:
            return f"cross street edge {eid}"
        k = idx[eid]
        label = f"route block {k + 1} of {len(route)}"
        if eid in load_edges:
            return f"{label} (a site block)"
        before = [i for i in site_idx if i < k]
        if before:
            return f"{label} ({k - max(before)} block(s) after a site block)"
        if site_idx:
            return f"{label} ({min(site_idx) - k} block(s) before the first site block)"
        return label

    def per_trip(row, key, eid):
        v = row.diagnostics["edges"].get(eid, {}).get(key, 0.0)
        return v / max(1, row.n_trips) * (len(rs) and 1)

    deltas = []
    # edge values are per-run totals averaged over runs; divide by trips per run
    n_b = max(1.0, base.n_trips / base.diagnostics.get("n_runs", 1))
    n_f = max(1.0, bad.n_trips / bad.diagnostics.get("n_runs", 1))
    for eid in route:
        b = base.diagnostics["edges"].get(eid, {})
        f = bad.diagnostics["edges"].get(eid, {})
        deltas.append({
            "edge": eid, "where": where(eid),
            "bus_time_loss_per_trip_s": (f.get("bus_timeLoss", 0) / n_f - b.get("bus_timeLoss", 0) / n_b),
            "general_occupancy_pct_change": f.get("all_occupancy", 0) - b.get("all_occupancy", 0),
            "general_speed_change_mps": f.get("all_speed", 0) - b.get("all_speed", 0),
        })
    deltas.sort(key=lambda d: -d["bus_time_loss_per_trip_s"])
    top = [d for d in deltas[:3] if d["bus_time_loss_per_trip_s"] > 0]
    total_loss = sum(max(0.0, d["bus_time_loss_per_trip_s"]) for d in deltas)
    lc_b, lc_f = base.bus_lane_changes_per_trip or 0.0, bad.bus_lane_changes_per_trip or 0.0
    site_occ = [d for d in deltas if "(a site block)" in d["where"]]
    upstream = [d for d in deltas if "before the first site" in d["where"]]
    occupied = min(1.0, at_level * change.duration_s / 3600.0 / max(1, len(change.sites)))
    chain = [
        f"At {at_level:g} arrivals/hour, vehicles at '{change.name}' stand in the curb lane for "
        f"{change.duration_s:g} s each, so each site is occupied about {occupied:.0%} of the time.",
        f"Buses change lanes {lc_f:.1f} times per trip, against {lc_b:.1f} without the change.",
    ]
    if site_occ:
        chain.append(f"General-traffic occupancy on the site block(s) changes by "
                     f"{fmean(d['general_occupancy_pct_change'] for d in site_occ):+.1f} percentage points on average, "
                     f"and general-traffic speed there by "
                     f"{fmean(d['general_speed_change_mps'] for d in site_occ) * 2.23694:+.1f} mph.")
    if upstream:
        worst_up = max(upstream, key=lambda d: d["general_occupancy_pct_change"])
        chain.append(f"Upstream of the first site, the largest general-traffic occupancy rise is "
                     f"{worst_up['general_occupancy_pct_change']:+.1f} points ({worst_up['where']}); a large rise "
                     f"there would mean the queue spills back past the sites.")
    if top:
        share = sum(d["bus_time_loss_per_trip_s"] for d in top) / total_loss * 100 if total_loss else 0
        on_sites = sum(d["bus_time_loss_per_trip_s"] for d in deltas if "(a site block)" in d["where"]
                       and d["bus_time_loss_per_trip_s"] > 0)
        chain.append(f"Buses lose {total_loss:.0f} s more per trip in total; "
                     f"{on_sites / total_loss * 100 if total_loss else 0:.0f}% of it on the site blocks. "
                     "The largest increases: " + "; ".join(
                         f"{d['where']} ({d['bus_time_loss_per_trip_s']:+.0f} s per trip)" for d in top)
                     + f" ({share:.0f}% of the added delay).")
    speed_pct = 100.0 * (bad.mean_speed_mph - base.mean_speed_mph) / base.mean_speed_mph
    p90_pct = 100.0 * (bad.p90_time_per_mile_s - base.p90_time_per_mile_s) / base.p90_time_per_mile_s
    chain.append(f"Mean bus speed changes {speed_pct:+.1f}% and 90th percentile travel time per mile "
                 f"{p90_pct:+.1f}% against the baseline.")
    if broke:
        chain.append(f"Result: {'; '.join(threshold.reasons)}.")
        summary = (f"Bus reliability breaks at about {threshold.level:.1f} arrivals/hour at '{change.name}' "
                   f"(traffic factor {threshold.traffic_factor:g}).")
    else:
        summary = (f"Bus reliability did not break for '{change.name}' up to {at_level:g} arrivals/hour at "
                   f"traffic factor {threshold.traffic_factor:g}; the chain below is for that highest level.")
    return {"summary": summary, "broke": broke, "level": at_level, "chain": chain, "deltas": deltas[:10],
            "speed_change_pct": speed_pct, "p90_change_pct": p90_pct,
            "bus_lane_changes_per_trip": {"baseline": lc_b, "at_level": lc_f}}


@dataclass(frozen=True)
class FixComparison:
    change: str
    fix: str
    thresholds: list[dict]


def compare_fix(change_rows: Sequence[StressRow], fix_rows: Sequence[StressRow], change: CurbChange, fix: CurbChange,
                criterion: ReliabilityCriterion = ReliabilityCriterion()) -> FixComparison:
    a = {t.traffic_factor: t for t in find_thresholds(change_rows, criterion)}
    b = {t.traffic_factor: t for t in find_thresholds(fix_rows, criterion)}
    out = []
    for tf in sorted(set(a) | set(b)):
        out.append({"traffic_factor": tf,
                    "threshold_without_fix": a[tf].level if tf in a else None,
                    "threshold_with_fix": b[tf].level if tf in b else None,
                    "max_level_tested": max(r.level for r in fix_rows if r.traffic_factor == tf)})
    return FixComparison(change.name, fix.name, out)


def rows_as_dicts(rows: Sequence[StressRow]) -> list[dict]:
    skip = ("diagnostics", "seed_results")
    return [{k: v for k, v in asdict(replace(r, diagnostics={}, seed_results=())).items() if k not in skip} for r in rows]
