"""Command-line entry point for the ACE rediscovery test."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Callable, Sequence

from citylab.adapters import SimulatorAdapter, SimulatorError, SumoAdapter, SumoCorridorSpec, SumoSpecError
from citylab.calibration import ObstructionConfig, ObstructionOption
from citylab.data import Corridor, DataValidationError, load_corridor_dataset
from citylab.evaluation import format_summary, run_evaluation, write_report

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
    return p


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
    try:
        ds = load_corridor_dataset(args.data_dir, args.corridor)
        adapter = adapter_factory(ds.corridor, args)
        report = run_evaluation(adapter, ds, space, seeds=range(args.seeds), obstruction=obstruction)
    except (DataValidationError, SimulatorError, SumoSpecError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    write_report(report, out)
    print(format_summary(report))
    print(f"\nWrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
