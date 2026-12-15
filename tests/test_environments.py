"""Tests for configurable actual-environment scenarios."""
from pathlib import Path
import unittest

from src.config import load_config
from src.environments import FloridaShoulderEnvironment, SummerBurnEnvironment, WinterDipEnvironment


ROOT = Path(__file__).resolve().parents[1]


class EnvironmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = load_config(project_root=ROOT)

    def test_environment_parameters_are_loaded_from_environment_toml(self):
        scenarios = self.config.environment.scenarios
        self.assertEqual(set(scenarios), {"florida_shoulder", "summer_burn", "winter_dip"})
        self.assertEqual(self.config.environment.duration_hours, 48)
        self.assertEqual(scenarios["florida_shoulder"].minimum_temperature_f, 52.0)
        self.assertEqual(scenarios["summer_burn"].maximum_temperature_f, 96.0)
        self.assertAlmostEqual(scenarios["winter_dip"].maximum_temperature_hour, 12.6666666667)

    def test_temperature_curves_preserve_previous_scenario_extrema(self):
        duration = self.config.environment.duration_hours
        scenarios = self.config.environment.scenarios
        shoulder = FloridaShoulderEnvironment(scenarios["florida_shoulder"], duration)
        summer = SummerBurnEnvironment(scenarios["summer_burn"], duration)
        winter = WinterDipEnvironment(scenarios["winter_dip"], duration)
        self.assertAlmostEqual(float(shoulder.outdoor_temps.max()), 86.0)
        self.assertAlmostEqual(float(shoulder.outdoor_temps.min()), 52.0)
        self.assertAlmostEqual(float(summer.outdoor_temps.max()), 96.0)
        self.assertAlmostEqual(float(summer.outdoor_temps.min()), 74.0)
        self.assertAlmostEqual(float(winter.outdoor_temps.max()), 55.0)
        self.assertAlmostEqual(float(winter.outdoor_temps.min()), 34.0)

    def test_solar_profile_is_configurable_and_stops_at_daylight_boundaries(self):
        scenario = self.config.environment.scenarios["florida_shoulder"]
        env = FloridaShoulderEnvironment(scenario, self.config.environment.duration_hours)
        self.assertEqual(float(env.solar_radiation[360]), 0.0)
        self.assertEqual(float(env.solar_radiation[1080]), 0.0)
        self.assertAlmostEqual(float(env.solar_radiation.max()), 2200.0)

    def test_environment_reports_actual_conditions_without_forecast_method(self):
        scenario = self.config.environment.scenarios["winter_dip"]
        env = WinterDipEnvironment(scenario, self.config.environment.duration_hours)
        conditions = env.get_conditions(720)
        self.assertEqual(conditions["scenario_date"], "2026-01-15")
        self.assertAlmostEqual(conditions["solar_weather_factor"], 0.05)
        self.assertFalse(hasattr(env, "get_12h_forecast"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
