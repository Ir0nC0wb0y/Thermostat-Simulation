"""Shared data contracts for thermostat decision algorithms."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import Any, Protocol


class EquipmentAction(IntEnum):
    """Normal HVAC actions understood by the equipment manager."""

    COOL = -1
    OFF = 0
    HEAT = 1
    FAN_ONLY = 2


@dataclass(frozen=True)
class EquipmentStatus:
    """Read-only equipment snapshot supplied to decision algorithms."""

    current_state: EquipmentAction
    elapsed_time_minutes: float
    minimum_runtime_remaining_minutes: float
    minimum_off_time_remaining_minutes: float
    changeover_remaining_minutes: float
    cycles_remaining: int


@dataclass(frozen=True)
class Measurements:
    """Thermostat-observable measurements; unavailable rates are None."""

    combined_temp: float
    rate_passive: float | None
    rate_active_cool: float | None
    rate_active_heat: float | None


@dataclass(frozen=True)
class DecisionContext:
    """Immutable snapshot of information available to a decision algorithm."""

    equipment: EquipmentStatus
    measurements: Measurements
    current_conditions: Any | None
    forecast: Any | None


@dataclass(frozen=True)
class Decision:
    """A decision algorithm's requested action and human-readable rationale."""

    requested_action: EquipmentAction
    reason: str


class DecisionController(Protocol):
    """Common interface implemented by each thermostat decision algorithm."""

    def evaluate(self, context: DecisionContext) -> Decision:
        ...
