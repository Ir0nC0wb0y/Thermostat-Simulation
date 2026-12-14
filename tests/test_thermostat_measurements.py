"""Tests for the mode-independent thermostat measurement layer."""

import unittest

from src.thermostat_measurements import TemperatureRateEstimator


class TemperatureRateEstimatorTests(unittest.TestCase):
    def test_rate_samples_are_attributed_to_preceding_equipment_state(self):
        estimator = TemperatureRateEstimator(
            passive_average_minutes=3,
            heating_average_minutes=3,
            heating_max_age_minutes=5,
            cooling_average_minutes=3,
            cooling_max_age_minutes=5,
        )
        estimator.update(0, 70.0, 0)
        estimator.update(1, 70.2, 0)  # preceding interval was passive
        self.assertAlmostEqual(estimator.rates.passive_f_per_hour, 12.0)
        self.assertIsNone(estimator.rates.heating_f_per_hour)

        estimator.update(2, 70.7, 1)  # preceding interval was heating
        self.assertAlmostEqual(estimator.rates.heating_f_per_hour, 30.0)
        self.assertAlmostEqual(estimator.rates.passive_f_per_hour, 12.0)

    def test_average_window_and_retention_age_are_independent(self):
        estimator = TemperatureRateEstimator(
            passive_average_minutes=2,
            heating_average_minutes=1,
            heating_max_age_minutes=3,
            cooling_average_minutes=1,
            cooling_max_age_minutes=3,
        )
        estimator.update(0, 70.0, 0)
        estimator.update(1, 70.5, 1)
        estimator.update(2, 70.6, 0)
        # The sample is retained, but outside the one-minute averaging window.
        self.assertIsNone(estimator.rates.heating_f_per_hour)
        self.assertEqual(len(estimator._observations["heating"]), 1)
        estimator.update(4, 70.8, 0)
        self.assertEqual(len(estimator._observations["heating"]), 0)

    def test_measurement_config_is_not_nested_under_smart_mode(self):
        from src.config import load_config
        config = load_config()
        self.assertEqual(config.measurements.passive_average_minutes, 45)
        self.assertEqual(config.measurements.heating_average_minutes, 60)
        self.assertEqual(config.measurements.heating_max_age_minutes, 180)


if __name__ == "__main__":
    unittest.main()
