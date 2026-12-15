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


class MeasurementSystem:
    """Acquire raw sensor readings and turn them into thermostat measurements.

    Sensor providers supply observations only. All blending, history, filtering,
    and rate estimation live here.
    """

    def __init__(self, sensor_provider, sensor_weights: dict[str, float], estimator: TemperatureRateEstimator, acquisition_interval_minutes: int = 1):
        if isinstance(acquisition_interval_minutes, bool) or not isinstance(acquisition_interval_minutes, int) or acquisition_interval_minutes < 1:
            raise ValueError("Sensor acquisition interval must be a positive integer number of minutes.")
        if set(sensor_provider.sensor_ids) != set(sensor_weights):
            raise ValueError("Sensor weights must exactly match the configured sensor provider IDs.")
        if any(isinstance(w, bool) or not isinstance(w, (int, float)) or not math.isfinite(w) or w <= 0 for w in sensor_weights.values()):
            raise ValueError("Sensor weights must be finite positive numbers.")
        self.sensor_provider = sensor_provider
        self.sensor_weights = dict(sensor_weights)
        self.estimator = estimator
        self.acquisition_interval_minutes = acquisition_interval_minutes
        self.last_acquisition_minute: int | None = None
        self.latest_measurements = None

    def acquire(self, available_temperatures: dict[str, float], minute: int, preceding_relay_state: int):
        from .thermostat_control import Measurements
        if self.last_acquisition_minute is not None:
            if minute <= self.last_acquisition_minute:
                raise ValueError("Measurement acquisition timestamps must increase.")
            if minute - self.last_acquisition_minute < self.acquisition_interval_minutes:
                return self.latest_measurements
        readings = self.sensor_provider.read(available_temperatures, minute)
        total_weight = sum(self.sensor_weights.values())
        combined = sum(r.temperature_f * self.sensor_weights[r.sensor_id] for r in readings) / total_weight
        rates = self.estimator.update(minute, combined, preceding_relay_state)
        self.last_acquisition_minute = minute
        self.latest_measurements = Measurements(
            combined_temp=combined,
            rate_passive=rates.passive_f_per_hour,
            rate_active_cool=rates.cooling_f_per_hour,
            rate_active_heat=rates.heating_f_per_hour,
        )
        return self.latest_measurements
