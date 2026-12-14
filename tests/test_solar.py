"""Tests for solar geometry and the simplified house solar-gain model."""
from datetime import datetime
from pathlib import Path
import sys
import unittest
from dataclasses import replace
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import load_config
from src.house import House
from src.solar import solar_position, surface_irradiance_w_m2
from src.environments import FloridaShoulderEnvironment, WinterDipEnvironment


class SolarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = load_config(project_root=ROOT)

    def test_solar_position_is_highest_near_local_solar_noon(self):
        tz = ZoneInfo("America/Chicago")
        morning = solar_position(datetime(2026, 6, 15, 9, tzinfo=tz), 30, -85)[0]
        noon = solar_position(datetime(2026, 6, 15, 13, tzinfo=tz), 30, -85)[0]
        evening = solar_position(datetime(2026, 6, 15, 17, tzinfo=tz), 30, -85)[0]
        self.assertGreater(noon, morning)
        self.assertGreater(noon, evening)

    def test_wall_orientation_changes_incident_solar(self):
        south = surface_irradiance_w_m2(45, 180, "south", 850)
        north = surface_irradiance_w_m2(45, 180, "north", 850)
        self.assertGreater(south, north)

    def test_clear_sky_produces_more_gain_than_overcast(self):
        clear_house = House(self.config.house)
        cloudy_house = House(self.config.house)
        clear_scenario = self.config.environment.scenarios["florida_shoulder"]
        cloudy_scenario = self.config.environment.scenarios["winter_dip"]
        duration = self.config.environment.duration_hours
        clear_env = FloridaShoulderEnvironment(clear_scenario, duration).get_conditions(720)
        cloudy_env = WinterDipEnvironment(cloudy_scenario, duration).get_conditions(720)
        clear_env["minute"] = 720
        cloudy_env["minute"] = 720
        clear_house.update_physics(clear_env, 0)
        cloudy_house.update_physics(cloudy_env, 0)
        self.assertGreater(clear_house.last_solar_gains_w, cloudy_house.last_solar_gains_w)
        self.assertGreater(clear_house.last_solar_gains_w, 0)

    def test_solar_can_be_disabled(self):
        house_config = replace(self.config.house, solar=replace(self.config.house.solar, enabled=False))
        house = House(house_config)
        scenario = self.config.environment.scenarios["florida_shoulder"]
        house.update_physics(FloridaShoulderEnvironment(scenario, self.config.environment.duration_hours).get_conditions(720), 0)
        self.assertEqual(house.last_solar_gains_w, 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
