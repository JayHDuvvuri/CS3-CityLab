"""Abstract interface between CityLab and a traffic microsimulator."""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from typing import Mapping

from citylab.scenario import Scenario, SimulationResult


class SimulatorError(RuntimeError):
    """A simulator run failed or returned unusable output."""


class SimulatorUnavailableError(SimulatorError):
    """The simulator backend is not installed or not configured."""


class SimulatorAdapter(ABC):
    """Contract every simulator backend must satisfy.

    - ``run`` takes a Scenario (observed inputs) and a mapping of fitted
      parameters, and returns a SimulationResult.
    - Runs with the same scenario, parameters, and seed return the same result.
    - ``run`` raises SimulatorUnavailableError if ``is_available()`` is False.
    - The returned mean bus speed is finite and positive, and at least one bus
      trip was observed. ``check_result`` enforces this.
    """

    name: str = "abstract"

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if the backend can run in this environment."""

    @abstractmethod
    def run(self, scenario: Scenario, params: Mapping[str, float]) -> SimulationResult:
        """Run one simulation and return its result."""

    def apply_curb_change(self, change) -> "SimulatorAdapter":
        """Return an adapter for the same corridor with ``change`` (a
        citylab.stress.CurbChange) built in. Backends that support stress
        testing override this."""
        raise NotImplementedError(f"{self.name} does not support curb changes")

    @staticmethod
    def check_result(result: SimulationResult) -> SimulationResult:
        """Validate a result against the contract; return it unchanged if valid."""
        speed = result.mean_bus_speed_mph
        if not (isinstance(speed, (int, float)) and math.isfinite(speed) and speed > 0):
            raise SimulatorError(f"invalid mean bus speed: {speed!r}")
        if result.n_bus_trips < 1:
            raise SimulatorError("simulation produced no completed bus trips")
        return result
