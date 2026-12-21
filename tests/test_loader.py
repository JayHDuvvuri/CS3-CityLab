from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path

import pytest

from citylab.data import DataValidationError, Phase, load_corridor_dataset
from citylab.data.loader import Corridor

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_corridor"


@pytest.fixture
def data_dir(tmp_path) -> Path:
    d = tmp_path / "data"
    shutil.copytree(FIXTURE, d)
    return d


def _replace(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text, f"{old!r} not in {path.name}"
    path.write_text(text.replace(old, new, 1))


def test_loads_fixture():
    ds = load_corridor_dataset(FIXTURE, "SYN-1")
    assert ds.corridor.route_ids == ("SYN1", "SYN2")
    assert ds.corridor.camera_start == date(2023, 4, 15)
    assert len(ds.speeds) == 9 * 2 * 2
    pre = ds.corridor_speeds(Phase.PRE)
    post = ds.corridor_speeds(Phase.POST)
    assert sorted({m for m, _ in pre}) == ["2023-01", "2023-02", "2023-03"]
    assert sorted({m for m, _ in post}) == ["2023-07", "2023-08", "2023-09"]
    # route mean removes the +/-0.2 offsets
    assert pre[("2023-01", "peak")] == pytest.approx(7.5)
    assert ds.inputs_for("2023-01", "peak") == {"bus_lane_violations_per_hour": 30.0}


def test_phase_classification():
    c = Corridor("X", "x", ("A",), date(2023, 4, 15), date(2023, 6, 15), None, "s")
    assert c.phase_of("2023-03") is Phase.PRE
    assert c.phase_of("2023-04") is Phase.TRANSITION
    assert c.phase_of("2023-06") is Phase.TRANSITION
    assert c.phase_of("2023-07") is Phase.POST
    c2 = Corridor("X", "x", ("A",), date(2023, 7, 1), date(2023, 7, 1), None, "s")
    assert c2.phase_of("2023-06") is Phase.PRE
    assert c2.phase_of("2023-07") is Phase.POST


def test_unknown_corridor(data_dir):
    with pytest.raises(DataValidationError, match="not found"):
        load_corridor_dataset(data_dir, "NOPE")


def test_missing_file(data_dir):
    (data_dir / "scenario_inputs.csv").unlink()
    with pytest.raises(DataValidationError, match="missing file"):
        load_corridor_dataset(data_dir, "SYN-1")


def test_missing_column(data_dir):
    _replace(data_dir / "bus_speeds.csv", "avg_speed_mph", "speed")
    with pytest.raises(DataValidationError, match="missing columns"):
        load_corridor_dataset(data_dir, "SYN-1")


@pytest.mark.parametrize(
    "file,old,new,match",
    [
        ("bus_speeds.csv", "SYN1,2023-01,peak,7.7000", "SYN1,2023-01,peak,abc", "numeric"),
        ("bus_speeds.csv", "SYN1,2023-01,peak,7.7000", "SYN1,2023-01,peak,-1", "outside"),
        ("bus_speeds.csv", "SYN1,2023-01,peak,7.7000", "SYN1,2023-01,peak,99", "outside"),
        ("bus_speeds.csv", "SYN1,2023-01,peak,7.7000", "SYN1,2023-01,peak,nan", "finite"),
        ("bus_speeds.csv", "SYN1,2023-01,peak", "SYN1,2023/01,peak", "YYYY-MM"),
        ("bus_speeds.csv", "SYN1,2023-01,peak", "SYN9,2023-01,peak", "not listed"),
        ("bus_speeds.csv", "SYN1,2023-01,peak", "SYN1,2023-02,peak", "duplicate"),
        ("bus_speeds.csv", "7.7000,SYNTHETIC", "7.7000,", "source is empty"),
        ("corridors.csv", "2023-04-15,2023-06-15", "2023-07-01,2023-06-15", "after enforcement_start"),
        ("corridors.csv", "2023-04-15,2023-06-15", "2023-04-15,15/06/2023", "YYYY-MM-DD"),
        ("corridors.csv", "SYN1;SYN2", ";", "route_ids"),
        ("scenario_inputs.csv", "2023-01,peak,bus_lane_violations_per_hour,30", "2023-01,peak,bus_lane_violations_per_hour,x", "numeric"),
        ("scenario_inputs.csv", "2023-01,off_peak,", "2023-01,peak,", "duplicate input"),
    ],
)
def test_invalid_values(data_dir, file, old, new, match):
    _replace(data_dir / file, old, new)
    with pytest.raises(DataValidationError, match=match):
        load_corridor_dataset(data_dir, "SYN-1")


def test_error_reports_line_number(data_dir):
    _replace(data_dir / "bus_speeds.csv", "SYN1,2023-01,peak,7.7000", "SYN1,2023-01,peak,abc")
    with pytest.raises(DataValidationError, match=r"bus_speeds\.csv:2:"):
        load_corridor_dataset(data_dir, "SYN-1")


def test_missing_inputs_for_observed_period(data_dir):
    path = data_dir / "scenario_inputs.csv"
    lines = [l for l in path.read_text().splitlines() if "2023-08,peak" not in l]
    path.write_text("\n".join(lines) + "\n")
    with pytest.raises(DataValidationError, match="no scenario inputs"):
        load_corridor_dataset(data_dir, "SYN-1")


def test_no_post_observations(data_dir):
    path = data_dir / "bus_speeds.csv"
    lines = [l for l in path.read_text().splitlines() if not any(m in l for m in ("2023-07", "2023-08", "2023-09"))]
    path.write_text("\n".join(lines) + "\n")
    with pytest.raises(DataValidationError, match="no post-enforcement"):
        load_corridor_dataset(data_dir, "SYN-1")
