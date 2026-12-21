"""Load and validate corridor configuration and observed bus speeds.

The schema is documented in docs/data_schema.md. All three files are CSV
with a header row. Validation errors name the file and line.
"""

from __future__ import annotations

import csv
import enum
import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from statistics import fmean
from typing import Iterator

CORRIDORS_FILE = "corridors.csv"
SPEEDS_FILE = "bus_speeds.csv"
INPUTS_FILE = "scenario_inputs.csv"

CORRIDOR_COLUMNS = ("corridor_id", "corridor_name", "route_ids", "camera_start", "enforcement_start", "sumo_config", "source")
SPEED_COLUMNS = ("corridor_id", "route_id", "month", "time_period", "avg_speed_mph", "source")
INPUT_COLUMNS = ("corridor_id", "month", "time_period", "input_name", "value", "source")

MAX_PLAUSIBLE_BUS_SPEED_MPH = 60.0
_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class DataValidationError(ValueError):
    """Input data does not match the documented schema."""


class Phase(str, enum.Enum):
    PRE = "pre"
    TRANSITION = "transition"
    POST = "post"


@dataclass(frozen=True)
class Corridor:
    corridor_id: str
    corridor_name: str
    route_ids: tuple[str, ...]
    camera_start: date
    enforcement_start: date
    sumo_config: str | None
    source: str

    def phase_of(self, month: str) -> Phase:
        """Classify a YYYY-MM month relative to camera and enforcement dates.

        PRE: the whole month is before cameras started.
        POST: the whole month is on or after the enforcement start.
        TRANSITION: anything in between (including the warning period).
        """
        first, last = _month_bounds(month)
        if last < self.camera_start:
            return Phase.PRE
        if first >= self.enforcement_start:
            return Phase.POST
        return Phase.TRANSITION


@dataclass(frozen=True)
class SpeedObservation:
    corridor_id: str
    route_id: str
    month: str
    time_period: str
    avg_speed_mph: float
    source: str
    bus_hours: float | None = None
    """Total bus operating hours behind ``avg_speed_mph`` (optional weight)."""


@dataclass
class CorridorDataset:
    corridor: Corridor
    speeds: list[SpeedObservation]
    inputs: dict[tuple[str, str], dict[str, float]] = field(default_factory=dict)

    def observations(self, phase: Phase) -> Iterator[SpeedObservation]:
        return (o for o in self.speeds if self.corridor.phase_of(o.month) is phase)

    def corridor_speeds(self, phase: Phase) -> dict[tuple[str, str], float]:
        """Corridor-level observed speed per (month, time_period).

        If ``bus_hours`` is given, route speeds are combined as total bus-miles
        over total bus-hours (sum(speed * hours) / sum(hours)), which is the
        same distance-over-time aggregation the SUMO adapter uses. Otherwise
        they are combined with an unweighted mean.
        """
        groups: dict[tuple[str, str], list[SpeedObservation]] = defaultdict(list)
        for o in self.observations(phase):
            groups[(o.month, o.time_period)].append(o)
        out: dict[tuple[str, str], float] = {}
        for k, obs in sorted(groups.items()):
            if all(o.bus_hours is not None for o in obs):
                hours = sum(o.bus_hours for o in obs)  # type: ignore[misc]
                out[k] = sum(o.avg_speed_mph * o.bus_hours for o in obs) / hours  # type: ignore[operator]
            else:
                out[k] = fmean(o.avg_speed_mph for o in obs)
        return out

    def inputs_for(self, month: str, time_period: str) -> dict[str, float]:
        try:
            return dict(self.inputs[(month, time_period)])
        except KeyError:
            raise DataValidationError(
                f"no scenario inputs for corridor {self.corridor.corridor_id!r}, "
                f"month {month}, time_period {time_period!r}"
            ) from None


def load_corridor_dataset(data_dir: Path | str, corridor_id: str) -> CorridorDataset:
    """Load one corridor's configuration, speeds, and scenario inputs from ``data_dir``."""
    data_dir = Path(data_dir)
    corridors = {c.corridor_id: c for c in _load_corridors(data_dir / CORRIDORS_FILE)}
    if corridor_id not in corridors:
        raise DataValidationError(f"corridor {corridor_id!r} not found in {data_dir / CORRIDORS_FILE}")
    corridor = corridors[corridor_id]
    speeds = _load_speeds(data_dir / SPEEDS_FILE, corridor)
    inputs = _load_inputs(data_dir / INPUTS_FILE, corridor)
    dataset = CorridorDataset(corridor, speeds, inputs)
    _check_coverage(dataset)
    return dataset


# --- internals ---


def _rows(path: Path, required: tuple[str, ...]) -> Iterator[tuple[int, dict[str, str]]]:
    if not path.is_file():
        raise DataValidationError(f"missing file: {path}")
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        header = reader.fieldnames or []
        missing = [c for c in required if c not in header]
        if missing:
            raise DataValidationError(f"{path}: missing columns {missing}")
        for row in reader:
            values = {k: (v or "").strip() for k, v in row.items() if k is not None}
            if not any(values.values()):
                continue
            yield reader.line_num, values


def _err(path: Path, line: int, msg: str) -> DataValidationError:
    return DataValidationError(f"{path.name}:{line}: {msg}")


def _required(path: Path, line: int, row: dict[str, str], col: str) -> str:
    val = row.get(col, "")
    if not val:
        raise _err(path, line, f"{col} is empty")
    return val


def _parse_date(path: Path, line: int, col: str, s: str) -> date:
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise _err(path, line, f"{col} must be YYYY-MM-DD, got {s!r}") from None


def _parse_month(path: Path, line: int, s: str) -> str:
    if not _MONTH_RE.match(s):
        raise _err(path, line, f"month must be YYYY-MM, got {s!r}")
    return s


def _parse_float(path: Path, line: int, col: str, s: str) -> float:
    try:
        x = float(s)
    except ValueError:
        raise _err(path, line, f"{col} must be numeric, got {s!r}") from None
    if not math.isfinite(x):
        raise _err(path, line, f"{col} must be finite, got {s!r}")
    return x


def _month_bounds(month: str) -> tuple[date, date]:
    y, m = int(month[:4]), int(month[5:7])
    first = date(y, m, 1)
    nxt = date(y + (m == 12), m % 12 + 1, 1)
    return first, date.fromordinal(nxt.toordinal() - 1)


def _load_corridors(path: Path) -> list[Corridor]:
    out: dict[str, Corridor] = {}
    for line, row in _rows(path, CORRIDOR_COLUMNS):
        cid = _required(path, line, row, "corridor_id")
        if cid in out:
            raise _err(path, line, f"duplicate corridor_id {cid!r}")
        routes = tuple(r.strip() for r in _required(path, line, row, "route_ids").split(";") if r.strip())
        if not routes:
            raise _err(path, line, "route_ids is empty")
        enforcement = _parse_date(path, line, "enforcement_start", _required(path, line, row, "enforcement_start"))
        camera = (
            _parse_date(path, line, "camera_start", row["camera_start"]) if row.get("camera_start") else enforcement
        )
        if camera > enforcement:
            raise _err(path, line, "camera_start is after enforcement_start")
        out[cid] = Corridor(
            corridor_id=cid,
            corridor_name=_required(path, line, row, "corridor_name"),
            route_ids=routes,
            camera_start=camera,
            enforcement_start=enforcement,
            sumo_config=row.get("sumo_config") or None,
            source=_required(path, line, row, "source"),
        )
    if not out:
        raise DataValidationError(f"{path}: no corridors")
    return list(out.values())


def _load_speeds(path: Path, corridor: Corridor) -> list[SpeedObservation]:
    seen: set[tuple[str, str, str]] = set()
    out: list[SpeedObservation] = []
    has_hours: set[bool] = set()
    for line, row in _rows(path, SPEED_COLUMNS):
        if _required(path, line, row, "corridor_id") != corridor.corridor_id:
            continue
        route = _required(path, line, row, "route_id")
        if route not in corridor.route_ids:
            raise _err(path, line, f"route_id {route!r} not listed for corridor {corridor.corridor_id!r}")
        month = _parse_month(path, line, _required(path, line, row, "month"))
        tp = _required(path, line, row, "time_period")
        speed = _parse_float(path, line, "avg_speed_mph", _required(path, line, row, "avg_speed_mph"))
        if not 0 < speed <= MAX_PLAUSIBLE_BUS_SPEED_MPH:
            raise _err(path, line, f"avg_speed_mph {speed} outside (0, {MAX_PLAUSIBLE_BUS_SPEED_MPH}]")
        key = (route, month, tp)
        if key in seen:
            raise _err(path, line, f"duplicate observation for route/month/time_period {key}")
        seen.add(key)
        hours = None
        if row.get("bus_hours"):
            hours = _parse_float(path, line, "bus_hours", row["bus_hours"])
            if hours <= 0:
                raise _err(path, line, f"bus_hours must be > 0, got {hours}")
        has_hours.add(hours is not None)
        if len(has_hours) > 1:
            raise _err(path, line, "bus_hours must be given for every row of a corridor or for none")
        out.append(
            SpeedObservation(corridor.corridor_id, route, month, tp, speed, _required(path, line, row, "source"), hours)
        )
    if not out:
        raise DataValidationError(f"{path}: no speed observations for corridor {corridor.corridor_id!r}")
    return out


def _load_inputs(path: Path, corridor: Corridor) -> dict[tuple[str, str], dict[str, float]]:
    out: dict[tuple[str, str], dict[str, float]] = defaultdict(dict)
    for line, row in _rows(path, INPUT_COLUMNS):
        if _required(path, line, row, "corridor_id") != corridor.corridor_id:
            continue
        month = _parse_month(path, line, _required(path, line, row, "month"))
        tp = _required(path, line, row, "time_period")
        name = _required(path, line, row, "input_name")
        value = _parse_float(path, line, "value", _required(path, line, row, "value"))
        _required(path, line, row, "source")
        if name in out[(month, tp)]:
            raise _err(path, line, f"duplicate input {name!r} for {month}/{tp}")
        out[(month, tp)][name] = value
    return dict(out)


def _check_coverage(ds: CorridorDataset) -> None:
    """Both phases need speeds. Post needs scenario inputs.

    Pre-period inputs are not required here, because some obstruction
    options fit the pre-period value instead of reading it. Calibration
    checks for the inputs it needs.
    """
    for phase in (Phase.PRE, Phase.POST):
        if not ds.corridor_speeds(phase):
            raise DataValidationError(
                f"corridor {ds.corridor.corridor_id!r} has no {phase.value}-enforcement speed observations"
            )
    missing = [k for k in ds.corridor_speeds(Phase.POST) if k not in ds.inputs]
    if missing:
        raise DataValidationError(f"no scenario inputs for post month/time_period {missing}")
