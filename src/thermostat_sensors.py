"""Sensor-provider boundary between house physics and thermostat measurements."""

from __future__ import annotations
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class SensorReading:
    sensor_id: str
    observed_minute: int
    temperature_f: float


class IdealSensorProvider:
    """Expose only configured room sensors; return raw, unfiltered readings."""

    def __init__(self, sensor_ids: tuple[str, ...] | list[str]):
        self.sensor_ids = tuple(sensor_ids)
        if not self.sensor_ids or len(set(self.sensor_ids)) != len(self.sensor_ids):
            raise ValueError("Ideal sensor provider requires unique configured sensor IDs.")

    def read(self, available_temperatures: dict[str, float], observed_minute: int) -> tuple[SensorReading, ...]:
        readings = []
        for sensor_id in self.sensor_ids:
            if sensor_id not in available_temperatures:
                raise KeyError(f"Configured sensor {sensor_id!r} has no physical source.")
            temperature = available_temperatures[sensor_id]
            if isinstance(temperature, bool) or not isinstance(temperature, (int, float)) or not math.isfinite(temperature):
                raise ValueError(f"Sensor {sensor_id!r} returned an invalid temperature.")
            readings.append(SensorReading(sensor_id, int(observed_minute), float(temperature)))
        return tuple(readings)
