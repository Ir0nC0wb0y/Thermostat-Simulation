"""Tests for the external weather-information provider."""
from pathlib import Path
import unittest

from src.config import load_config, ConfigError
from src.environments import FloridaShoulderEnvironment
from src.forecast import SimulationWeatherProvider, WeatherForecast

ROOT = Path(__file__).resolve().parents[1]


class WeatherProviderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = load_config(project_root=ROOT)

    def make_provider(self):
        cfg = self.config.environment
        scenario = cfg.scenarios["florida_shoulder"]
        env = FloridaShoulderEnvironment(scenario, cfg.duration_hours)
        return env, SimulationWeatherProvider(env, cfg.forecast)

    def test_forecast_has_25_hourly_points_from_now_through_24_hours(self):
        _, provider = self.make_provider()
        current, forecast = provider.update(0)
        self.assertIsInstance(forecast, WeatherForecast)
        self.assertEqual(len(forecast.points), 25)
        self.assertEqual([p.horizon_hours for p in forecast.points], list(range(25)))
        self.assertEqual(forecast.points[0].valid_minute, 0)
        self.assertEqual(forecast.points[-1].valid_minute, 1440)
        self.assertEqual(forecast.points[0].outdoor_temperature_f, current.outdoor_temperature_f)

    def test_current_conditions_update_independently_of_forecast(self):
        _, provider = self.make_provider()
        current0, forecast0 = provider.update(0)
        current1, forecast1 = provider.update(15)
        self.assertIs(current0, current1)
        self.assertIs(forecast0, forecast1)
        current2, forecast2 = provider.update(30)
        self.assertEqual(current2.observed_minute, 30)
        self.assertIs(forecast0, forecast2)

    def test_forecast_refreshes_on_configured_hourly_cadence(self):
        _, provider = self.make_provider()
        _, first = provider.update(0)
        _, same = provider.update(120)
        _, refreshed = provider.update(180)
        self.assertIs(first, same)
        self.assertIsNot(first, refreshed)
        self.assertEqual(refreshed.issued_minute, 180)

    def test_uncertainty_does_not_decrease_with_horizon(self):
        _, provider = self.make_provider()
        _, forecast = provider.update(0)
        temperatures = [p.temperature_uncertainty_f for p in forecast.points]
        solar = [p.solar_uncertainty_w_m2 for p in forecast.points]
        self.assertEqual(temperatures, sorted(temperatures))
        self.assertEqual(solar, sorted(solar))

    def test_same_seed_reproduces_forecast(self):
        _, a = self.make_provider()
        _, b = self.make_provider()
        self.assertEqual(a.update(0)[1], b.update(0)[1])

    def test_current_conditions_schedule_validation(self):
        self.assertIn(self.config.environment.forecast.current_conditions_interval_minutes, (15, 30, 60))


if __name__ == "__main__":
    unittest.main()
