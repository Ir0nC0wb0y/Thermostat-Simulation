"""Tests for generic scheduled internal sensible heat gains."""

from pathlib import Path
import sys
import unittest
from dataclasses import replace

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import load_config
from src.house import House


class InternalGainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = load_config(project_root=PROJECT_ROOT)

    def test_background_and_schedules_are_applied_by_time(self):
        house = House(self.config.house)
        # 02:00: background only.
        house.update_physics({"outdoor_temp": 72.0, "minute": 120}, 0)
        self.assertAlmostEqual(house.last_internal_gains_w, 350.0)
        # 17:30: background + occupants + lights + electronics + cooking.
        house.update_physics({"outdoor_temp": 72.0, "minute": 1050}, 0)
        self.assertAlmostEqual(house.last_internal_gains_w, 2200.0)

    def test_disabled_internal_gains_are_zero(self):
        gains = replace(self.config.house.internal_gains, enabled=False)
        house_config = replace(self.config.house, internal_gains=gains)
        house = House(house_config)
        house.update_physics({"outdoor_temp": 72.0, "minute": 1050}, 0)
        self.assertEqual(house.last_internal_gains_w, 0.0)

    def test_room_assigned_load_is_local(self):
        house = House(self.config.house)
        _, by_zone = house._active_internal_gains(1050)
        # The kitchen receives its own 1,200 W cooking load in addition
        # to its proportional share of whole-house gains.
        self.assertGreater(by_zone["kitchen"], 1200.0)
        self.assertLess(by_zone["bedroom_1"], 500.0)

    def test_internal_gains_add_heat(self):
        with_gains = House(self.config.house, start_temp=72.0)
        no_gains_config = replace(
            self.config.house,
            internal_gains=replace(self.config.house.internal_gains, enabled=False),
        )
        without_gains = House(no_gains_config, start_temp=72.0)
        conditions = {"outdoor_temp": 72.0, "minute": 1050}
        for _ in range(60):
            with_gains.update_physics(conditions, 0)
            without_gains.update_physics(conditions, 0)
        self.assertGreater(
            sum(with_gains.zone_temps.values()),
            sum(without_gains.zone_temps.values()),
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
