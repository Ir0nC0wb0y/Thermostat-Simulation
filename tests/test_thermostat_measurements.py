"""Tests for the mode-independent thermostat measurement layer."""

import unittest
import pytest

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


def test_ideal_sensor_provider_exposes_only_configured_sensors():
    from src.thermostat_sensors import IdealSensorProvider

    provider = IdealSensorProvider(("living_room", "bedroom_1"))
    readings = provider.read(
        {"living_room": 71.0, "bedroom_1": 69.0, "attic": 95.0}, 12
    )
    assert [reading.sensor_id for reading in readings] == ["living_room", "bedroom_1"]
    assert all(reading.observed_minute == 12 for reading in readings)
    assert [reading.temperature_f for reading in readings] == [71.0, 69.0]


def test_measurement_system_blends_sensor_readings_and_estimates_rates():
    from src.thermostat_sensors import IdealSensorProvider
    from src.thermostat_measurements import MeasurementSystem, TemperatureRateEstimator

    provider = IdealSensorProvider(("living_room", "bedroom_1"))
    system = MeasurementSystem(
        provider,
        {"living_room": 1.0, "bedroom_1": 1.0},
        TemperatureRateEstimator(),
    )
    first = system.acquire({"living_room": 70.0, "bedroom_1": 72.0}, 0, 0)
    second = system.acquire({"living_room": 71.0, "bedroom_1": 73.0}, 1, 0)
    assert first.combined_temp == 71.0
    assert second.combined_temp == 72.0
    assert second.rate_passive == 60.0


def test_measurement_system_rejects_unconfigured_sensor_weight():
    from src.thermostat_sensors import IdealSensorProvider
    from src.thermostat_measurements import MeasurementSystem, TemperatureRateEstimator

    provider = IdealSensorProvider(("living_room",))
    with pytest.raises(ValueError, match="exactly match"):
        MeasurementSystem(
            provider,
            {"living_room": 1.0, "attic": 0.5},
            TemperatureRateEstimator(),
        )
