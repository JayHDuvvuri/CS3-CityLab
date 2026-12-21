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
        return self.check_result(SimulationResult(mean_bus_speed_mph=speed, n_bus_trips=10))
