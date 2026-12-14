"""Mode-independent thermostat measurement calculations."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class TemperatureRates:
    """Measured blended-temperature response, in degrees F per hour."""

    passive_f_per_hour: float | None = None
    heating_f_per_hour: float | None = None
    cooling_f_per_hour: float | None = None


class TemperatureRateEstimator:
    """Maintain independent, state-attributed temperature-rate histories.

    A temperature change observed at minute N is attributed to the actual
    equipment state that was active during minute N-1.
    """

    def __init__(
        self,
        passive_average_minutes: int = 45,
        heating_average_minutes: int = 60,
        heating_max_age_minutes: int = 180,
        cooling_average_minutes: int = 60,
        cooling_max_age_minutes: int = 180,
    ):
        settings = {
            "passive": (passive_average_minutes, passive_average_minutes),
            "heating": (heating_average_minutes, heating_max_age_minutes),
            "cooling": (cooling_average_minutes, cooling_max_age_minutes),
        }
        for name, (average, max_age) in settings.items():
            for label, value in (("average window", average), ("maximum age", max_age)):
                if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                    raise ValueError(f"{name} {label} must be a positive integer.")
            if average > max_age:
                raise ValueError(f"{name} average window cannot exceed maximum age.")

        self._settings = settings
        self._observations = {name: deque() for name in settings}
        self._previous_temperature: float | None = None
        self._previous_minute: int | None = None
        self.rates = TemperatureRates()

    def update(self, minute: int, blended_temperature_f: float, preceding_relay_state: int) -> TemperatureRates:
        """Add the latest observation and return the current measured rates."""
        if self._previous_temperature is not None:
            if self._previous_minute is not None and minute <= self._previous_minute:
                raise ValueError("Measurement timestamps must increase.")
            delta = blended_temperature_f - self._previous_temperature
            signal = (
                "heating" if preceding_relay_state == 1
                else "cooling" if preceding_relay_state == -1
                else "passive"
            )
            self._observations[signal].append((minute, delta))

        values = {}
        for name, bucket in self._observations.items():
            average_window, max_age = self._settings[name]
            cutoff = minute - max_age
            while bucket and bucket[0][0] <= cutoff:
                bucket.popleft()
            average_cutoff = minute - average_window
            recent = [delta for timestamp, delta in bucket if timestamp > average_cutoff]
            values[name] = (sum(recent) / len(recent) * 60.0) if recent else None

        self._previous_temperature = float(blended_temperature_f)
        self._previous_minute = minute
        self.rates = TemperatureRates(
            passive_f_per_hour=values["passive"],
            heating_f_per_hour=values["heating"],
            cooling_f_per_hour=values["cooling"],
        )
        return self.rates
