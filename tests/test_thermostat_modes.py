"""Unit tests for conventional thermostat modes and mode selection.

Run from the project root:
    py tests/test_thermostat_modes.py
"""

from pathlib import Path
import sys
import unittest
import tempfile
import shutil

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.thermostat import Thermostat
from src.thermostat_heat import HeatMode
from src.thermostat_cool import CoolMode
from src.thermostat_auto import AutoMode
from src.config import load_config


class HeatModeTests(unittest.TestCase):
    def test_heating_hysteresis(self):
        mode = HeatMode(setpoint_f=69.0, switching_differential_f=0.5)
        self.assertEqual(mode.process_control_loop(68.6), 0)
        self.assertEqual(mode.process_control_loop(68.5), 1)
        self.assertEqual(mode.process_control_loop(68.8), 1)
        self.assertEqual(mode.process_control_loop(69.0), 0)
        self.assertEqual(mode.process_control_loop(68.8), 0)
        self.assertEqual(mode.process_control_loop(68.5), 1)

    def test_configurable_two_degree_differential(self):
        mode = HeatMode(setpoint_f=69.0, switching_differential_f=2.0)
        self.assertEqual(mode.process_control_loop(67.1), 0)
        self.assertEqual(mode.process_control_loop(67.0), 1)


class CoolModeTests(unittest.TestCase):
    def test_cooling_hysteresis(self):
        mode = CoolMode(setpoint_f=74.0, switching_differential_f=0.5)
        self.assertEqual(mode.process_control_loop(74.4), 0)
        self.assertEqual(mode.process_control_loop(74.5), -1)
        self.assertEqual(mode.process_control_loop(74.2), -1)
        self.assertEqual(mode.process_control_loop(74.0), 0)
        self.assertEqual(mode.process_control_loop(74.2), 0)
        self.assertEqual(mode.process_control_loop(74.5), -1)


class AutoModeTests(unittest.TestCase):
    def test_auto_composes_heat_and_cool(self):
        mode = AutoMode(69.0, 74.0, 0.5)
        self.assertEqual(mode.process_control_loop(68.5), 1)
        self.assertEqual(mode.process_control_loop(69.0), 0)
        self.assertEqual(mode.process_control_loop(74.5), -1)
        self.assertEqual(mode.process_control_loop(74.0), 0)


class WrapperTests(unittest.TestCase):
    def setUp(self):
        self.weights = {"living_room": 1.0, "bedroom_1": 0.6}
        self.readings = {"living_room": 70.0, "bedroom_1": 68.0}

    def test_off_never_activates_relays(self):
        mode = Thermostat("off", self.weights)
        self.assertIsNone(mode.controller)
        for _ in range(3):
            self.assertEqual(mode.process_control_loop(_, self.readings, [0] * 200)[0], 0)

    def test_fan_only_always_runs_fan(self):
        mode = Thermostat("fan_only", self.weights)
        self.assertEqual(mode.process_control_loop(0, self.readings, [0] * 200)[0], 2)

    def test_heat_mode_uses_weighted_sensor_blend(self):
        mode = Thermostat("heat", self.weights, 0.5, heat_setpoint_f=69.0)
        relay, passive_rate, average, requested = mode.process_control_loop(0, self.readings, [])
        self.assertAlmostEqual(average, (70.0 + 68.0 * 0.6) / 1.6)
        self.assertEqual(relay, 0)
        self.assertEqual(passive_rate, 0.0)

    def test_config_loads_off_and_differential(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            shutil.copy2(PROJECT_ROOT / "house.toml", temp_root / "house.toml")
            shutil.copy2(PROJECT_ROOT / "config.toml", temp_root / "config.toml")
            shutil.copy2(PROJECT_ROOT / "thermostat.toml", temp_root / "thermostat.toml")
            shutil.copy2(PROJECT_ROOT / "environment.toml", temp_root / "environment.toml")
            config_text = (PROJECT_ROOT / "thermostat.toml").read_text()
            config_text = config_text.replace('active_mode = "auto"', 'active_mode = "off"')
            config_text = config_text.replace(
                "set_point_hysterisis_f = 0.5",
                "set_point_hysterisis_f = 2.0",
            )
            (temp_root / "thermostat.toml").write_text(config_text)

            config = load_config(project_root=temp_root)
            self.assertEqual(config.thermostat.mode, "off")
            self.assertIsNone(config.thermostat.smart_setpoint_c)
            self.assertAlmostEqual(
                config.thermostat.switching_differential_c * 9.0 / 5.0, 2.0
            )
            self.assertEqual(config.measurements.passive_average_minutes, 45)
            self.assertEqual(config.measurements.heating_average_minutes, 60)
            self.assertEqual(config.measurements.heating_max_age_minutes, 180)
            self.assertEqual(config.measurements.cooling_average_minutes, 60)
            self.assertEqual(config.measurements.cooling_max_age_minutes, 180)
            self.assertEqual(config.thermostat.equipment.fan_on_delay, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
