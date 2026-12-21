"""Command-line entry point for the ACE rediscovery test."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Callable, Sequence

from citylab.adapters import SimulatorAdapter, SimulatorError, SumoAdapter, SumoCorridorSpec, SumoSpecError
from citylab.calibration import ObstructionConfig, ObstructionOption
from citylab.data import Corridor, DataValidationError, load_corridor_dataset
import csv
import json
import time

from citylab.evaluation import format_summary, run_evaluation, write_report
from citylab.sensitivity import DEFAULT_MULTIPLIERS, format_table, obstruction_sensitivity, rows_as_dicts

AdapterFactory = Callable[[Corridor, argparse.Namespace], SimulatorAdapter]


def _sumo_factory(corridor: Corridor, args: argparse.Namespace) -> SimulatorAdapter:
    spec = SumoCorridorSpec.from_json(corridor.sumo_config) if corridor.sumo_config else None
    return SumoAdapter(spec=spec, sumo_binary=args.sumo_binary)


def parse_param(spec: str) -> tuple[str, list[float]]:
    """Parse ``name=v1,v2,...`` into a parameter grid entry."""
    name, sep, values = spec.partition("=")
    if not sep or not name.strip() or not values.strip():
        raise argparse.ArgumentTypeError(f"expected name=v1,v2,... got {spec!r}")
    try:
        return name.strip(), [float(v) for v in values.split(",")]
    except ValueError:
        raise argparse.ArgumentTypeError(f"non-numeric value in {spec!r}") from None


def parse_floats(spec: str) -> list[float]:
    try:
        return [float(v) for v in spec.split(",")]
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected v1,v2,... got {spec!r}") from None


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Calibrate on pre-enforcement data, predict post-enforcement bus speed change, "
        "and compare with observed change."
    )
    p.add_argument("--data-dir", type=Path, required=True, help="directory with the CSVs in docs/data_schema.md")
    p.add_argument("--corridor", required=True, help="corridor_id from corridors.csv")
    p.add_argument(
        "--param", type=parse_param, action="append", required=True, metavar="NAME=V1,V2,...",
        help="candidate values for one calibration parameter (repeatable)",
    )
    p.add_argument(
        "--obstruction-option", choices=[o.value for o in ObstructionOption], default=ObstructionOption.FIT_PRE.value,
        help="how the pre-period obstruction input is obtained (default fit_pre; see calibration.py)",
    )
    p.add_argument(
        "--pre-obstruction", type=parse_floats, default=None, metavar="V1,V2,...",
        help="candidate pre-period obstruction rates (events/hour) to fit; required for fit_pre",
    )
    p.add_argument("--seeds", type=int, default=1, help="simulation replications per scenario (default 1)")
    p.add_argument("--out", type=Path, default=None, help="results JSON path (default results/ace_rediscovery_<corridor>.json)")
    p.add_argument("--sumo-binary", default="sumo")
    p.add_argument("--workers", type=int, default=1, help="parallel simulations (default 1)")
    p.add_argument(
        "--sweep-reference-file", type=Path, default=None,
        help="run the Option D sensitivity sweep; CSV with time_period and violations_per_hour columns "
        "giving the reference pre-period obstruction rate",
    )
    p.add_argument(
        "--sweep-reference-label", default="",
        help="description of the reference rate, written to the output (e.g. 'warning-period rate, provisional')",
    )
    p.add_argument(
        "--sweep-multipliers", type=parse_floats, default=list(DEFAULT_MULTIPLIERS), metavar="M1,M2,...",
        help="multiples of the reference rate (default 0.5,1,2)",
    )
    return p


def read_reference(path: Path) -> dict[str, float]:
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    try:
        return {r["time_period"]: float(r["violations_per_hour"]) for r in rows}
    except (KeyError, ValueError) as exc:
        raise DataValidationError(f"{path}: need time_period and violations_per_hour columns ({exc})") from None


def _progress(label: str):
    start = time.monotonic()

    def cb(i: int, n: int, runs: int) -> None:
        if i == n or i % max(1, n // 20) == 0:
            print(f"  [{label}] candidate {i}/{n}, {runs} unique runs, {time.monotonic() - start:.0f} s",
                  file=sys.stderr, flush=True)
    return cb


def main(argv: Sequence[str] | None = None, adapter_factory: AdapterFactory = _sumo_factory) -> int:
    args = build_parser().parse_args(argv)
    if args.seeds < 1:
        print("error: --seeds must be >= 1", file=sys.stderr)
        return 2
    option = ObstructionOption(args.obstruction_option)
    if option is ObstructionOption.FIT_PRE and not args.pre_obstruction:
        print("error: --obstruction-option fit_pre needs --pre-obstruction candidates", file=sys.stderr)
        return 2
    obstruction = ObstructionConfig(option=option, pre_candidates=tuple(args.pre_obstruction or ()))
    space = dict(args.param)
    out = args.out or Path("results") / f"ace_rediscovery_{args.corridor}.json"
    if args.workers < 1:
        print("error: --workers must be >= 1", file=sys.stderr)
        return 2
    seeds = range(args.seeds)
    try:
        ds = load_corridor_dataset(args.data_dir, args.corridor)
        adapter = adapter_factory(ds.corridor, args)
        t0 = time.monotonic()
        report = run_evaluation(adapter, ds, space, seeds=seeds, obstruction=obstruction,
                                workers=args.workers, progress=_progress("calibration"))
        main_s = time.monotonic() - t0
        sweep = None
        if args.sweep_reference_file:
            reference = read_reference(args.sweep_reference_file)
            t1 = time.monotonic()
            rows = obstruction_sensitivity(adapter, ds, space, reference, args.sweep_multipliers, seeds,
                                           workers=args.workers, progress=_progress("sweep"))
            sweep = {
                "reference_rate": reference,
                "reference_label": args.sweep_reference_label or "unlabeled",
                "reference_file": str(args.sweep_reference_file),
                "multipliers": list(args.sweep_multipliers),
                "wall_time_s": round(time.monotonic() - t1, 1),
                "rows": rows_as_dicts(rows),
            }
    except (DataValidationError, SimulatorError, SumoSpecError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    write_report(report, out)
    extra = {"wall_time_s": round(main_s, 1), "seeds": args.seeds, "workers": args.workers,
             "param_grid": {k: list(v) for k, v in space.items()}}
    if sweep is not None:
        extra["sensitivity_sweep"] = sweep
    data = json.loads(out.read_text())
    data.update(extra)
    out.write_text(json.dumps(data, indent=2) + "\n")
    print(format_summary(report))
    if sweep is not None:
        print(f"\nOption D sensitivity sweep; reference: {sweep['reference_label']} {sweep['reference_rate']}")
        print(format_table(rows))
    print(f"\nWrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
