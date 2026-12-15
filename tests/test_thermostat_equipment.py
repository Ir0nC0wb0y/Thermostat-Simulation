"""Tests for shared thermostat equipment runtime constraints."""

import unittest

from src.thermostat_equipment import ThermostatEquipment


class EquipmentTests(unittest.TestCase):
    def test_minimum_active_time_holds_conditioning_after_request_ends(self):
        equipment = ThermostatEquipment(min_active_time=5)
        self.assertEqual(equipment.apply(1, 0), 1)
        for minute in range(1, 5):
            self.assertEqual(equipment.apply(0, minute), 1)
        self.assertEqual(equipment.apply(0, 5), 0)

    def test_minimum_inactive_time_delays_restart(self):
        equipment = ThermostatEquipment(min_inactive_time=3)
        self.assertEqual(equipment.apply(1, 0), 1)
        self.assertEqual(equipment.apply(0, 1), 0)
        self.assertEqual(equipment.apply(1, 2), 0)
        self.assertEqual(equipment.apply(1, 3), 0)
        self.assertEqual(equipment.apply(1, 4), 1)

    def test_changeover_lockout_is_separate_from_minimum_inactive_time(self):
        equipment = ThermostatEquipment(
            min_inactive_time=5,
            min_heat_cool_changeover_time=10,
        )
        self.assertEqual(equipment.apply(-1, 0), -1)
        self.assertEqual(equipment.apply(0, 1), 0)
        for minute in range(2, 10):
            self.assertEqual(equipment.apply(1, minute), 0)
        self.assertEqual(equipment.apply(1, 10), 0)
        self.assertEqual(equipment.apply(1, 11), 1)

    def test_same_mode_restart_does_not_use_changeover_lockout(self):
        equipment = ThermostatEquipment(
            min_inactive_time=2,
            min_heat_cool_changeover_time=30,
        )
        self.assertEqual(equipment.apply(1, 0), 1)
        self.assertEqual(equipment.apply(0, 1), 0)
        self.assertEqual(equipment.apply(1, 2), 0)
        self.assertEqual(equipment.apply(1, 3), 1)

    def test_circulation_runs_in_minimum_duration_blocks(self):
        equipment = ThermostatEquipment(
            min_fan_time_per_hour=15,
            min_fan_time=5,
        )
        states = [equipment.apply(0, minute) for minute in range(60)]
        fan_minutes = [i for i, state in enumerate(states) if state == 2]
        self.assertEqual(fan_minutes, list(range(5)) + list(range(20, 25)) + list(range(40, 45)))

    def test_circulation_blocks_are_spread_instead_of_bunched_at_hour_end(self):
        equipment = ThermostatEquipment(
            min_fan_time_per_hour=15,
            min_fan_time=5,
        )
        states = [equipment.apply(0, minute) for minute in range(120)]
        for end_minute in range(60, 120):
            window = states[end_minute - 59:end_minute + 1]
            self.assertGreaterEqual(sum(state == 2 for state in window), 15)

    def test_conditioning_runtime_counts_toward_fan_requirement(self):
        equipment = ThermostatEquipment(
            min_fan_time_per_hour=15,
            min_fan_time=5,
        )
        states = [equipment.apply(1, minute) for minute in range(20)]
        self.assertTrue(all(state == 1 for state in states))
        self.assertEqual(equipment._fan_minutes_in_window(), 20)

    def test_circulation_is_skipped_when_conditioning_has_satisfied_requirement(self):
        equipment = ThermostatEquipment(
            min_fan_time_per_hour=15,
            min_fan_time=5,
        )
        states = [equipment.apply(1, minute) for minute in range(15)]
        states.extend(equipment.apply(0, minute) for minute in range(15, 25))
        self.assertTrue(all(state == 0 for state in states[15:25]))

    def test_normal_off_request_respects_minimum_runtime(self):
        equipment = ThermostatEquipment(min_active_time=3)
        self.assertEqual(equipment.apply(1, 0), 1)
        self.assertEqual(equipment.apply(0, 1), 1)
        self.assertEqual(equipment.apply(0, 2), 1)
        self.assertEqual(equipment.apply(0, 3), 0)

    def test_fan_only_request_runs_fan_when_idle(self):
        equipment = ThermostatEquipment(min_active_time=10)
        self.assertEqual(equipment.apply(2, 0), 2)

    def test_max_cycles_per_hour(self):
        equipment = ThermostatEquipment(max_cycles_per_hour=2)
        self.assertEqual(equipment.apply(1, 0), 1)
        self.assertEqual(equipment.apply(0, 1), 0)
        self.assertEqual(equipment.apply(1, 2), 1)
        self.assertEqual(equipment.apply(0, 3), 0)
        self.assertEqual(equipment.apply(1, 4), 0)

    def test_fan_off_delay(self):
        equipment = ThermostatEquipment(fan_off_delay=2)
        self.assertEqual(equipment.apply(1, 0), 1)
        self.assertEqual(equipment.apply(0, 1), 2)
        self.assertEqual(equipment.apply(0, 2), 2)
        self.assertEqual(equipment.apply(0, 3), 0)

    def test_fan_on_delay_precedes_conditioning(self):
        equipment = ThermostatEquipment(fan_on_delay=2)
        self.assertEqual(equipment.apply(1, 0), 2)
        self.assertEqual(equipment.apply(1, 1), 2)
        self.assertEqual(equipment.apply(1, 2), 1)

    def test_fan_on_delay_resets_when_conditioning_request_clears(self):
        equipment = ThermostatEquipment(fan_on_delay=2)
        self.assertEqual(equipment.apply(1, 0), 2)
        self.assertEqual(equipment.apply(0, 1), 0)
        self.assertEqual(equipment.apply(1, 2), 2)
        self.assertEqual(equipment.apply(1, 3), 2)
        self.assertEqual(equipment.apply(1, 4), 1)

    def test_equipment_status_reports_remaining_restrictions(self):
        equipment = ThermostatEquipment(
            min_active_time=5,
            min_inactive_time=3,
            min_heat_cool_changeover_time=10,
            max_cycles_per_hour=2,
        )
        initial = equipment.get_status(0)
        self.assertEqual(initial.minimum_off_time_remaining_minutes, 0)
        self.assertEqual(initial.cycles_remaining, 2)

        equipment.apply(1, 0)
        active = equipment.get_status(1)
        self.assertEqual(active.elapsed_time_minutes, 1)
        self.assertEqual(active.minimum_runtime_remaining_minutes, 4)

        equipment.apply(0, 5)
        inactive = equipment.get_status(5)
        self.assertEqual(inactive.minimum_off_time_remaining_minutes, 3)
        self.assertEqual(inactive.changeover_remaining_minutes, 10)
        self.assertEqual(inactive.cycles_remaining, 1)

    def test_estop_immediately_overrides_minimum_runtime_and_fan_delay(self):
        equipment = ThermostatEquipment(min_active_time=30, fan_off_delay=20)
        self.assertEqual(equipment.apply(1, 0), 1)
        equipment.estop("critical temperature sensor lost", 1)
        self.assertEqual(equipment.actual_state, 0)
        self.assertTrue(equipment.estop_latched)
        self.assertEqual(equipment.estop_reason, "critical temperature sensor lost")
        self.assertEqual(equipment.apply(1, 2), 0)
        self.assertEqual(equipment.apply(2, 3), 0)

    def test_estop_status_reports_off_and_unlimited_cycle_capacity(self):
        equipment = ThermostatEquipment()
        status = equipment.get_status(0)
        self.assertEqual(int(status.current_state), 0)
        self.assertEqual(status.minimum_runtime_remaining_minutes, 0)
        self.assertEqual(status.minimum_off_time_remaining_minutes, 0)
        self.assertGreater(status.cycles_remaining, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
