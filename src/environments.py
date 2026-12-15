"""Deterministic actual-weather scenarios for the house simulation."""

import numpy as np
from .config import EnvironmentScenarioConfig


def _daily_temperature(hour: float | np.ndarray, config: EnvironmentScenarioConfig):
    """Smooth daily curve with explicitly configured minimum and maximum times."""
    h = np.asarray(hour, dtype=float) % 24.0
    min_hour = config.minimum_temperature_hour
    max_hour = config.maximum_temperature_hour
    rise_duration = (max_hour - min_hour) % 24.0
    phase = (h - min_hour) % 24.0
    fall_duration = 24.0 - rise_duration
    low, high = config.minimum_temperature_f, config.maximum_temperature_f
    rising = low + (high - low) * 0.5 * (1.0 - np.cos(np.pi * phase / rise_duration))
    falling_phase = phase - rise_duration
    falling = high - (high - low) * 0.5 * (1.0 - np.cos(np.pi * falling_phase / fall_duration))
    return np.where(phase <= rise_duration, rising, falling)


def _daily_solar(hour: float | np.ndarray, peak: float, start: float, end: float):
    h = np.asarray(hour, dtype=float) % 24.0
    result = np.zeros_like(h, dtype=float)
    daylight = (h > start) & (h < end)
    result[daylight] = peak * np.sin(np.pi * (h[daylight] - start) / (end - start))
    return result


class Environment:
    """Generate actual outdoor temperature and solar conditions."""

    def __init__(self, config: EnvironmentScenarioConfig, duration_hours: float):
        self.config = config
        self.scenario_date = config.date
        self.solar_weather_factor = float(config.solar_weather_factor)
        self.total_minutes = int(round(duration_hours * 60.0))
        self.time_axis = np.arange(self.total_minutes)
        hours = self.time_axis / 60.0
        self.outdoor_temps = _daily_temperature(hours, config)
        self.solar_radiation = _daily_solar(
            hours, config.solar_peak_w_m2, config.solar_start_hour, config.solar_end_hour
        )

    def get_conditions(self, minute: int) -> dict:
        if not 0 <= minute < self.total_minutes:
            raise IndexError(f"Environment minute {minute} is outside the simulation.")
        return {
            "outdoor_temp": float(self.outdoor_temps[minute]),
            "solar_load": float(self.solar_radiation[minute]),
            "scenario_date": self.scenario_date,
            "solar_weather_factor": self.solar_weather_factor,
        }


class FloridaShoulderEnvironment(Environment):
    """Representative spring shoulder-season scenario."""


class SummerBurnEnvironment(Environment):
    """Representative hot summer scenario."""


class WinterDipEnvironment(Environment):
    """Representative winter cold-snap scenario."""
