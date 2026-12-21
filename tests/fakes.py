"""Test doubles. Not a traffic model; used only to exercise CityLab logic."""

from __future__ import annotations

from typing import Mapping

from citylab.adapters.base import SimulatorAdapter, SimulatorUnavailableError
from citylab.scenario import Scenario, SimulationResult


class FakeAdapter(SimulatorAdapter):
    """Deterministic closed-form stand-in for a simulator.

    speed = free_speed_mph / (1 + violations_per_hour * blockage_delay_s / 3600)

    The formula is arbitrary; it only needs to be deterministic and to respond
    to both a fitted parameter and a scenario input.
    """

    name = "fake"

    def __init__(self, available: bool = True) -> None:
        self.available = available
        self.calls: list[tuple[Scenario, dict[str, float]]] = []

    def is_available(self) -> bool:
        return self.available

    def run(self, scenario: Scenario, params: Mapping[str, float]) -> SimulationResult:
        if not self.available:
            raise SimulatorUnavailableError("fake adapter disabled")
        self.calls.append((scenario, dict(params)))
        v = scenario.inputs.get("bus_lane_violations_per_hour", 0.0)
        speed = params["free_speed_mph"] / (1.0 + v * params["blockage_delay_s"] / 3600.0)
        # proposed curb change (stress tests): extra delay, worse at higher traffic
        load = scenario.inputs.get("loading_events_per_hour", 0.0) if self.change is not None else 0.0
        traffic = params.get("background_scale", 1.0)
        speed = speed / (1.0 + load * 0.01 * traffic ** 2)
        # ten trips of one mile with deterministic spread
        durs = tuple(3600.0 / speed * (1.0 + 0.02 * (i - 4.5) * (1 + load * 0.05 * traffic)) for i in range(10))
        meta = {"trip_durations_s": durs, "trip_lengths_m": (1609.344,) * 10}
        return self.check_result(SimulationResult(mean_bus_speed_mph=speed, n_bus_trips=10, metadata=meta))

    change = None

    def apply_curb_change(self, change):
        other = FakeAdapter(self.available)
        other.change = change
        other.calls = self.calls
        return other


def synthetic_sumo_spec(tmp_path, **overrides):
    """A SumoCorridorSpec for a made-up two-edge corridor.

    SYNTHETIC: edge ids, positions, and headway are invented for tests. The
    network file is an empty placeholder; it is never loaded by SUMO in tests.
    """
    from citylab.adapters.sumo_inputs import BlockageSite, BusStopSpec, SumoCorridorSpec

    net = tmp_path / "synthetic.net.xml"
    net.write_text("<net/>\n")
    kwargs = dict(
        net_file=net,
        bus_route_edges=("e1", "e2"),
        bus_stops=(BusStopSpec("stop_a", "e1_0", 50.0, 70.0), BusStopSpec("stop_b", "e2_0", 30.0, 50.0)),
        blockage_sites=(BlockageSite("e1_0", 120.0), BlockageSite("e2_0", 90.0)),
        bus_headway_s=300.0,
        begin_s=0.0,
        end_s=3600.0,
    )
    kwargs.update(overrides)
    return SumoCorridorSpec(**kwargs)
