"""External weather-information provider for the thermostat simulation.

The provider receives actual weather observations as an input source, but the
thermostat receives only immutable current-condition and forecast snapshots.
Forecast values are generated from the scenario's configured weather model
with bounded issuance-level errors; future actual environment arrays are never
read by the provider.
"""

from __future__ import annotations
from dataclasses import dataclass
import math
import numpy as np

from .environments import _daily_solar, _daily_temperature


@dataclass(frozen=True)
class CurrentConditions:
    observed_minute: int
    received_minute: int
    outdoor_temperature_f: float
    solar_load_w_m2: float


@dataclass(frozen=True)
class ForecastPoint:
    horizon_hours: int
    valid_minute: int
    outdoor_temperature_f: float
    solar_load_w_m2: float
    temperature_uncertainty_f: float
    solar_uncertainty_w_m2: float


@dataclass(frozen=True)
class WeatherForecast:
    issued_minute: int
    received_minute: int
    points: tuple[ForecastPoint, ...]

    def __post_init__(self):
        if len(self.points) != 25:
            raise ValueError("Weather forecast must contain exactly 25 points (T=0 through T+24h).")
        if tuple(p.horizon_hours for p in self.points) != tuple(range(25)):
            raise ValueError("Forecast points must be ordered hourly from T=0 through T+24h.")

    def legacy_temperature_minutes(self, horizon_hours: int = 12) -> list[float]:
        """Minute-resolution compatibility view for the legacy Smart controller."""
        hours = np.arange(horizon_hours * 60 + 1, dtype=float) / 60.0
        source_hours = np.array([p.horizon_hours for p in self.points], dtype=float)
        temperatures = np.array([p.outdoor_temperature_f for p in self.points], dtype=float)
        return np.interp(hours, source_hours, temperatures).tolist()


class SimulationWeatherProvider:
    """Generate noisy current observations and coherent imperfect forecasts."""

    def __init__(self, environment, config):
        self.environment = environment
        self.config = config
        self.rng = np.random.default_rng(config.random_seed)
        self.current_conditions: CurrentConditions | None = None
        self.forecast: WeatherForecast | None = None
        self._temperature_forecast_error = None
        self._solar_forecast_scale = None

    def _update_current_conditions(self, minute: int) -> None:
        actual = self.environment.get_conditions(minute)
        cfg = self.config
        temperature = actual["outdoor_temp"] + cfg.temperature_bias_f
        temperature += self.rng.normal(0.0, cfg.temperature_noise_std_f)
        solar = max(0.0, actual["solar_load"] * (1.0 + cfg.solar_bias_fraction))
        if actual["solar_load"] > 0:
            solar *= max(0.0, 1.0 + self.rng.normal(0.0, cfg.solar_noise_std_fraction))
        self.current_conditions = CurrentConditions(
            observed_minute=minute,
            received_minute=minute,
            outdoor_temperature_f=float(temperature),
            solar_load_w_m2=float(solar),
        )

    def _issue_forecast(self, minute: int) -> None:
        cfg = self.config
        scenario = self.environment.config
        mean = (scenario.minimum_temperature_f + scenario.maximum_temperature_f) / 2.0
        amplitude = (scenario.maximum_temperature_f - scenario.minimum_temperature_f) / 2.0
        mean_offset = self.rng.uniform(-cfg.temperature_mean_offset_max_f, cfg.temperature_mean_offset_max_f)
        magnitude_scale = 1.0 + self.rng.uniform(
            -cfg.temperature_magnitude_error_max_fraction,
            cfg.temperature_magnitude_error_max_fraction,
        )
        peak_shift = self.rng.uniform(
            -cfg.temperature_peak_timing_error_max_hours,
            cfg.temperature_peak_timing_error_max_hours,
        )
        solar_scale = 1.0 + self.rng.uniform(
            -cfg.solar_magnitude_error_max_fraction,
            cfg.solar_magnitude_error_max_fraction,
        )
        predicted_mean = mean + mean_offset
        predicted_amplitude = amplitude * magnitude_scale
        predicted_max_hour = (scenario.maximum_temperature_hour + peak_shift) % 24.0
        predicted_min_hour = (scenario.minimum_temperature_hour + peak_shift) % 24.0

        class ForecastCurve:
            minimum_temperature_f = predicted_mean - predicted_amplitude
            maximum_temperature_f = predicted_mean + predicted_amplitude
            minimum_temperature_hour = predicted_min_hour
            maximum_temperature_hour = predicted_max_hour

        points = []
        for horizon in range(25):
            valid_minute = minute + horizon * 60
            hour_of_day = (valid_minute % 1440) / 60.0
            predicted_temp = float(_daily_temperature(hour_of_day, ForecastCurve))
            predicted_solar = float(_daily_solar(
                hour_of_day,
                scenario.solar_peak_w_m2 * solar_scale,
                scenario.solar_start_hour,
                scenario.solar_end_hour,
            ))
            # Uncertainty grows with horizon. The six configured forecast
            # parameters bound coherent issuance errors and uncertainty growth.
            horizon_fraction = horizon / 24.0
            temp_uncertainty = (
                cfg.temperature_mean_offset_max_f
                + amplitude * cfg.temperature_magnitude_error_max_fraction
                + amplitude * cfg.uncertainty_growth_max_fraction * horizon_fraction
            )
            solar_uncertainty = (
                scenario.solar_peak_w_m2
                * (cfg.solar_magnitude_error_max_fraction
                   + cfg.uncertainty_growth_max_fraction * horizon_fraction)
            )
            points.append(ForecastPoint(
                horizon_hours=horizon,
                valid_minute=valid_minute,
                outdoor_temperature_f=predicted_temp,
                solar_load_w_m2=max(0.0, predicted_solar),
                temperature_uncertainty_f=float(temp_uncertainty),
                solar_uncertainty_w_m2=float(solar_uncertainty),
            ))

        # T=0 is the current observation included in this forecast issuance.
        if self.current_conditions is not None:
            points[0] = ForecastPoint(
                horizon_hours=0,
                valid_minute=minute,
                outdoor_temperature_f=self.current_conditions.outdoor_temperature_f,
                solar_load_w_m2=self.current_conditions.solar_load_w_m2,
                temperature_uncertainty_f=cfg.temperature_noise_std_f,
                solar_uncertainty_w_m2=(scenario.solar_peak_w_m2 * cfg.solar_noise_std_fraction),
            )
        self.forecast = WeatherForecast(minute, minute, tuple(points))

    def update(self, minute: int) -> tuple[CurrentConditions, WeatherForecast]:
        if self.current_conditions is None or minute - self.current_conditions.observed_minute >= self.config.current_conditions_interval_minutes:
            self._update_current_conditions(minute)
        interval = self.config.forecast_update_interval_hours * 60
        if self.forecast is None or minute % interval == 0:
            self._issue_forecast(minute)
        return self.current_conditions, self.forecast
