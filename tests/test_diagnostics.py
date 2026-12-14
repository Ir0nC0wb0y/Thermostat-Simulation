import csv
import tempfile
import unittest
import zipfile
from pathlib import Path

from src.config import load_config
from src.diagnostics import (
    calculate_performance_metrics,
    format_performance_summary,
    write_scenario_log,
    create_run_archive,
    calculate_temperature_rate_signals,
)


class DiagnosticsTests(unittest.TestCase):
    def test_metrics_use_actual_relay_states_in_target_day_window(self):
        states = [0] * 2880
        temps = [70.0] * 2880
        # Deliberately active outside the target day: must not be counted.
        states[100:110] = [1] * 10
        # Two calls inside T0..T+24h, plus passive fan time.
        states[720:725] = [1] * 5
        states[730:740] = [2] * 10
        states[740:750] = [-1] * 10
        temps[720] = 68.0
        temps[2159] = 73.0

        metrics = calculate_performance_metrics(states, temps)
        self.assertEqual(metrics["active_minutes"], 15)
        self.assertEqual(metrics["fan_minutes"], 10)
        self.assertEqual(metrics["conditioning_calls"], 2)
        self.assertAlmostEqual(metrics["cycles_per_hour"], 2 / 24)
        self.assertEqual(metrics["average_call_minutes"], 7.5)
        self.assertEqual(metrics["minimum_call_minutes"], 5)
        self.assertEqual(metrics["temperature_range_f"], 5.0)

    def test_call_duration_metrics_exclude_calls_clipped_by_window_boundaries(self):
        states = [0] * 2880
        temps = [70.0] * 2880
        # This call began before T0 and continues into the reporting window.
        states[719:723] = [1] * 4
        # A complete call fully contained within T0..T+24h.
        states[800:805] = [1] * 5
        # This call begins inside the window and continues beyond T+24h.
        states[2158:2163] = [-1] * 5

        metrics = calculate_performance_metrics(states, temps)
        self.assertEqual(metrics["active_minutes"], 10)
        self.assertEqual(metrics["conditioning_calls"], 1)
        self.assertEqual(metrics["average_call_minutes"], 5)
        self.assertEqual(metrics["minimum_call_minutes"], 5)
        self.assertAlmostEqual(metrics["cycles_per_hour"], 1 / 24)

    def test_log_contains_room_weather_control_and_equipment_data(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write_scenario_log(
                Path(directory), "scenario.csv", [ -12.0, -11.9833 ],
                [70.0, 71.0], [100.0, 200.0], [1.0, 2.0], [0.0, 0.0], [0.0, 0.0],
                {"living_room": [70.1, 70.2]}, [70.0, 70.1],
                [0, 1], [0, 1], ["request_idle", "request_accepted"],
            )
            with path.open(newline="", encoding="utf-8") as file:
                rows = list(csv.DictReader(file))
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[1]["room_living_room_temperature_f"], "70.200")
            self.assertEqual(rows[1]["actual_relay_label"], "HEAT")
            self.assertEqual(rows[1]["equipment_reason"], "request_accepted")

    def test_temperature_rate_buckets_retain_recent_observations_and_expire_old_ones(self):
        # Each interval is attributed to the relay state active during it.
        # Heating observations are +0.5°F/min; a long idle interval does not
        # dilute them, but they expire once older than the configured age.
        states = [1, 1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0]
        temps = [70.0, 70.5, 71.0, 71.1, 71.2, 71.3, 71.8, 71.9, 72.0, 72.1, 72.2, 72.3]
        passive, heating, cooling = calculate_temperature_rate_signals(
            temps, states, passive_average_minutes=3,
            heating_average_minutes=4, heating_max_age_minutes=4,
            cooling_average_minutes=2, cooling_max_age_minutes=4,
        )
        self.assertAlmostEqual(heating[1], 30.0)
        self.assertAlmostEqual(heating[5], 30.0)  # recent samples, no idle zero dilution
        self.assertTrue(heating[10] != heating[10])  # all heating samples expired -> NaN
        self.assertTrue(cooling[5] != cooling[5])  # no cooling observations
        self.assertTrue(passive[3] == passive[3])

    def test_temperature_rate_uses_interval_state_and_passive_bucket_expires(self):
        states = [0, 0, 1, 1, 0, 0, 0]
        temps = [70.0, 70.1, 70.6, 71.1, 71.2, 71.3, 71.4]
        passive, heating, cooling = calculate_temperature_rate_signals(
            temps, states, passive_average_minutes=2,
            heating_average_minutes=2, heating_max_age_minutes=2,
            cooling_average_minutes=2, cooling_max_age_minutes=2,
        )
        self.assertAlmostEqual(passive[1], 6.0)
        self.assertAlmostEqual(heating[3], 30.0)
        self.assertTrue(passive[5] == passive[5])
        self.assertTrue(heating[6] != heating[6])

    def test_logging_can_be_disabled_in_configuration(self):
        project_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "house.toml").write_text((project_root / "house.toml").read_text())
            (root / "thermostat.toml").write_text((project_root / "thermostat.toml").read_text())
            (root / "environment.toml").write_text((project_root / "environment.toml").read_text())
            config_text = (project_root / "config.toml").read_text()
            config_text = config_text.replace("save_logs = true", "save_logs = false")
            (root / "config.toml").write_text(config_text)
            config = load_config(project_root=root)
            self.assertFalse(config.logging.save_logs)
            self.assertEqual(config.logging.output_directory, (root / "output/logs").resolve())


    def test_run_archiving_can_be_disabled_in_configuration(self):
        project_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "house.toml").write_text((project_root / "house.toml").read_text())
            (root / "thermostat.toml").write_text((project_root / "thermostat.toml").read_text())
            (root / "environment.toml").write_text((project_root / "environment.toml").read_text())
            config_text = (project_root / "config.toml").read_text()
            config_text = config_text.replace(
                "create_run_archive = true", "create_run_archive = false"
            )
            (root / "config.toml").write_text(config_text)
            config = load_config(project_root=root)
            self.assertFalse(config.archiving.create_run_archive)

    def test_run_archiving_defaults_to_enabled_when_section_is_omitted(self):
        project_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "house.toml").write_text((project_root / "house.toml").read_text())
            (root / "thermostat.toml").write_text((project_root / "thermostat.toml").read_text())
            (root / "environment.toml").write_text((project_root / "environment.toml").read_text())
            config_text = (project_root / "config.toml").read_text()
            start = config_text.index("[archiving]")
            config_text = config_text[:start]
            (root / "config.toml").write_text(config_text)
            config = load_config(project_root=root)
            self.assertTrue(config.archiving.create_run_archive)

    def test_summary_has_requested_scenarios(self):
        text = format_performance_summary([
            ("Florida Shoulder", {"active_minutes": 60, "fan_minutes": 0,
             "cycles_per_hour": 1.0, "average_call_minutes": 10,
             "minimum_call_minutes": 5, "temperature_range_f": 2.0,
             "conditioning_calls": 24}),
        ])
        self.assertIn("T0 to T+24h", text)
        self.assertIn("Florida Shoulder", text)
        self.assertIn("Active Conditioning Time", text)

    def test_run_archive_contains_outputs_configuration_and_summary(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "config.toml").write_text("[plotting]\nsave_plots = true\n")
            (root / "house.toml").write_text("[house]\nconditioned_area_ft2 = 1750\n")
            (root / "environment.toml").write_text((Path(__file__).resolve().parents[1] / "environment.toml").read_text())
            output = root / "output"
            logs = output / "logs"
            plots = output / "plots"
            logs.mkdir(parents=True)
            plots.mkdir(parents=True)
            log_path = logs / "scenario.csv"
            plot_path = plots / "scenario.png"
            log_path.write_text("time,temperature\n0,70\n")
            plot_path.write_bytes(b"fake-png")

            archive_path = create_run_archive(
                [log_path, plot_path], root, "THERMOSTAT PERFORMANCE SUMMARY"
            )

            self.assertTrue(archive_path.parent == output)
            self.assertRegex(archive_path.name, r"thermostat-simulation_\d{6}-\d{6}\.zip")
            with zipfile.ZipFile(archive_path) as archive:
                names = set(archive.namelist())
            self.assertIn("output/logs/scenario.csv", names)
            self.assertIn("output/plots/scenario.png", names)
            self.assertIn("config/config.toml", names)
            self.assertIn("config/house.toml", names)
            self.assertIn("performance_summary.txt", names)
            self.assertIn("run_manifest.json", names)


if __name__ == "__main__":
    unittest.main()
