"""Deterministic actual-weather scenarios for the house simulation.

Forecast generation deliberately does not live here. Environments describe
what actually happens; an external forecast provider will independently
estimate those conditions for the thermostat.
"""

import numpy as np

from .config import EnvironmentScenarioConfig


class Environment:
    """Generate actual outdoor temperature and solar scenario conditions."""

    def __init__(self, config: EnvironmentScenarioConfig, duration_hours: float):
        self.config = config
        self.scenario_date = config.date
        self.solar_weather_factor = float(config.solar_weather_factor)
        self.total_minutes = int(round(duration_hours * 60.0))
        self.time_axis = np.arange(self.total_minutes)

        peak_minute = config.outdoor_temp_peak_hour * 60.0
        self.outdoor_temps = config.outdoor_temp_mean_f + config.outdoor_temp_amplitude_f * np.cos(
            2.0 * np.pi * (self.time_axis - peak_minute) / 1440.0
        )

        self.solar_radiation = np.zeros(self.total_minutes, dtype=float)
        daylight_start = config.solar_start_hour * 60.0
        daylight_end = config.solar_end_hour * 60.0
        daylight_duration = daylight_end - daylight_start
        minute_of_day = self.time_axis % 1440
        daylight = (minute_of_day > daylight_start) & (minute_of_day < daylight_end)
        self.solar_radiation[daylight] = config.solar_peak_w_m2 * np.sin(
            np.pi * (minute_of_day[daylight] - daylight_start) / daylight_duration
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
