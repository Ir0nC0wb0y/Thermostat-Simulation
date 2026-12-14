"""CSV simulation logging and target-day thermostat performance metrics."""

from __future__ import annotations

import csv
import json
import zipfile
from datetime import datetime
from pathlib import Path


RELAY_LABELS = {-1: "COOL", 0: "IDLE", 1: "HEAT", 2: "FAN_ONLY"}
TARGET_START_MINUTE = 12 * 60
TARGET_END_MINUTE = TARGET_START_MINUTE + 24 * 60


def _duration(minutes: int) -> str:
    hours, remainder = divmod(int(minutes), 60)
    return f"{hours:02d}:{remainder:02d}"


def calculate_temperature_rate_signals(
    temperatures: list[float],
    actual_states: list[int],
    passive_average_minutes: int = 45,
    heating_average_minutes: int = 60,
    heating_max_age_minutes: int = 180,
    cooling_average_minutes: int = 60,
    cooling_max_age_minutes: int = 180,
) -> tuple[list[float], list[float], list[float]]:
    """Calculate state-attributed temperature rates from recent observations.

    Average windows determine which observations contribute to the rate. Active
    heating/cooling max ages determine how long their observations remain valid.
    Passive observations use their averaging window as their validity horizon.
    Inactive minutes are never inserted as zero-valued observations.
    """
    from collections import deque
    import math

    if len(temperatures) != len(actual_states):
        raise ValueError("Temperature and relay-state series must have equal lengths.")
    settings = {
        "passive": (passive_average_minutes, passive_average_minutes),
        "heat": (heating_average_minutes, heating_max_age_minutes),
        "cool": (cooling_average_minutes, cooling_max_age_minutes),
    }
    for name, (average, max_age) in settings.items():
        for label, value in (("average window", average), ("maximum age", max_age)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} {label} must be a positive integer.")
        if average > max_age:
            raise ValueError(f"{name} average window cannot exceed maximum age.")

    buckets = {name: deque() for name in settings}
    output = {name: [] for name in settings}
    for minute in range(len(temperatures)):
        if minute:
            delta = temperatures[minute] - temperatures[minute - 1]
            previous_state = actual_states[minute - 1]
            signal = "heat" if previous_state == 1 else "cool" if previous_state == -1 else "passive"
            buckets[signal].append((minute, delta))

        for name, bucket in buckets.items():
            average_window, max_age = settings[name]
            retention_cutoff = minute - max_age
            while bucket and bucket[0][0] <= retention_cutoff:
                bucket.popleft()
            average_cutoff = minute - average_window
            recent = [delta for timestamp, delta in bucket if timestamp > average_cutoff]
            output[name].append(sum(recent) / len(recent) * 60.0 if recent else math.nan)

    return output["passive"], output["heat"], output["cool"]


def write_scenario_log(
    output_directory: Path,
    filename: str,
    time_hours: list[float],
    outdoor_temperatures: list[float],
    solar_loads: list[float],
    temperature_trends: list[float],
    heating_temperature_rates: list[float],
    cooling_temperature_rates: list[float],
    room_temperatures: dict[str, list[float]],
    thermostat_temperatures: list[float],
    requested_states: list[int],
    actual_states: list[int],
    equipment_reasons: list[str],
    internal_gains_w: list[float] | None = None,
    attic_temperatures: list[float] | None = None,
    attic_to_ceiling_w: list[float] | None = None,
    wall_solar_by_zone: dict[str, list[float]] | None = None,
    room_net_flux_by_zone: dict[str, list[float]] | None = None,
    attic_solar_w: list[float] | None = None,
    attic_node_temperatures: dict[str, list[float]] | None = None,
    slab_temperatures: list[float] | None = None,
) -> Path:
    """Write one complete minute-resolution CSV for a scenario (temperatures in °F)."""
    output_directory.mkdir(parents=True, exist_ok=True)
    path = output_directory / filename
    room_names = list(room_temperatures)
    fieldnames = [
        "simulation_minute",
        "time_from_T0_hours",
        "outdoor_temperature_f",
        "solar_load_input",
        "internal_sensible_gains_w",
        "attic_temperature_f",
        *([f"{name}_temperature_f" for name in (attic_node_temperatures or {})]),
        "slab_temperature_f",
        "attic_to_ceiling_heat_transfer_w",
        "attic_solar_gain_w",
        *([f"wall_solar_gain_{name}_w" for name in (wall_solar_by_zone or {})]),
        *([f"room_net_heat_rate_{name}_w" for name in (room_net_flux_by_zone or {})]),
        "thermostat_temperature_f",
        "thermostat_temperature_change_f",
        "temperature_change_relay_state",
        "temperature_change_relay_label",
        "passive_temperature_rate_f_per_hour",
        "active_heating_temperature_rate_f_per_hour",
        "active_cooling_temperature_rate_f_per_hour",
        *[f"room_{name}_temperature_f" for name in room_names],
        "requested_relay_state",
        "requested_relay_label",
        "actual_relay_state",
        "actual_relay_label",
        "equipment_reason",
    ]
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        for index in range(len(time_hours)):
            row = {
                "simulation_minute": index,
                "time_from_T0_hours": f"{time_hours[index]:.4f}",
                "outdoor_temperature_f": f"{outdoor_temperatures[index]:.3f}",
                "solar_load_input": f"{solar_loads[index]:.3f}",
                "internal_sensible_gains_w": f"{(internal_gains_w[index] if internal_gains_w is not None else 0.0):.3f}",
                "attic_temperature_f": f"{(attic_temperatures[index] if attic_temperatures is not None else 0.0):.3f}",
                "slab_temperature_f": f"{(slab_temperatures[index] if slab_temperatures is not None else 0.0):.3f}",
                "attic_to_ceiling_heat_transfer_w": f"{(attic_to_ceiling_w[index] if attic_to_ceiling_w is not None else 0.0):.3f}",
                "attic_solar_gain_w": f"{(attic_solar_w[index] if attic_solar_w is not None else 0.0):.3f}",
                "thermostat_temperature_f": f"{thermostat_temperatures[index]:.3f}",
                "thermostat_temperature_change_f": (
                    f"{thermostat_temperatures[index] - thermostat_temperatures[index - 1]:.3f}"
                    if index > 0 else ""
                ),
                "temperature_change_relay_state": actual_states[index - 1] if index > 0 else "",
                "temperature_change_relay_label": RELAY_LABELS[actual_states[index - 1]] if index > 0 else "",
                "passive_temperature_rate_f_per_hour": f"{temperature_trends[index]:.3f}" if temperature_trends[index] == temperature_trends[index] else "",
                "active_heating_temperature_rate_f_per_hour": f"{heating_temperature_rates[index]:.3f}" if heating_temperature_rates[index] == heating_temperature_rates[index] else "",
                "active_cooling_temperature_rate_f_per_hour": f"{cooling_temperature_rates[index]:.3f}" if cooling_temperature_rates[index] == cooling_temperature_rates[index] else "",
                "requested_relay_state": requested_states[index],
                "requested_relay_label": RELAY_LABELS[requested_states[index]],
                "actual_relay_state": actual_states[index],
                "actual_relay_label": RELAY_LABELS[actual_states[index]],
                "equipment_reason": equipment_reasons[index],
            }
            for name, values in (attic_node_temperatures or {}).items():
                row[f"{name}_temperature_f"] = f"{values[index]:.3f}"
            for name in room_names:
                row[f"room_{name}_temperature_f"] = f"{room_temperatures[name][index]:.3f}"
                if wall_solar_by_zone is not None:
                    row[f"wall_solar_gain_{name}_w"] = f"{wall_solar_by_zone[name][index]:.3f}"
                if room_net_flux_by_zone is not None:
                    row[f"room_net_heat_rate_{name}_w"] = f"{room_net_flux_by_zone[name][index]:.3f}"
            writer.writerow(row)
    return path


def calculate_performance_metrics(
    actual_states: list[int], thermostat_temperatures: list[float]
) -> dict[str, float | int | str]:
    """Calculate actual-output metrics over exactly T0 through T+24 hours."""
    states = actual_states[TARGET_START_MINUTE:TARGET_END_MINUTE]
    temperatures = thermostat_temperatures[TARGET_START_MINUTE:TARGET_END_MINUTE]
    if len(states) != 1440 or len(temperatures) != 1440:
        raise ValueError("A full 48-hour simulation is required for T0 to T+24h metrics.")
    if len(actual_states) <= TARGET_END_MINUTE:
        raise ValueError("Relay states must include the minute immediately after the reporting window.")

    active_minutes = sum(state in (-1, 1) for state in states)
    fan_minutes = sum(state == 2 for state in states)

    # Call-duration statistics should describe complete calls, not fragments
    # clipped by the reporting window. Conditioning time above still includes
    # every active minute inside T0..T+24h.
    calls: list[int] = []
    call_start: int | None = None
    call_state: int | None = None

    def finish_call(end_offset: int) -> None:
        nonlocal call_start, call_state
        if call_start is None:
            return
        started_before_window = (
            call_start == 0 and actual_states[TARGET_START_MINUTE - 1] in (-1, 1)
        )
        continues_after_window = (
            end_offset == len(states)
            and actual_states[TARGET_END_MINUTE] in (-1, 1)
        )
        if not started_before_window and not continues_after_window:
            calls.append(end_offset - call_start)
        call_start = None
        call_state = None

    for offset, state in enumerate(states):
        if state in (-1, 1):
            if state != call_state:
                finish_call(offset)
                call_start = offset
                call_state = state
        else:
            finish_call(offset)
    finish_call(len(states))

    count = len(calls)
    return {
        "active_minutes": active_minutes,
        "fan_minutes": fan_minutes,
        "cycles_per_hour": count / 24.0,
        "average_call_minutes": sum(calls) / count if count else 0,
        "minimum_call_minutes": min(calls) if calls else 0,
        "temperature_range_f": max(temperatures) - min(temperatures),
        "conditioning_calls": count,
    }


def format_performance_summary(scenarios: list[tuple[str, dict]]) -> str:
    """Format scenario metrics as a copy-friendly ASCII table."""
    rows = [
        ("Active Conditioning Time", lambda m: _duration(m["active_minutes"])),
        ("Passive Fan Time", lambda m: _duration(m["fan_minutes"])),
        ("Active Cycles per Hour", lambda m: f'{m["cycles_per_hour"]:.1f}'),
        ("Average Conditioning Call Duration", lambda m: _duration(round(m["average_call_minutes"]))),
        ("Minimum Conditioning Call Duration", lambda m: _duration(m["minimum_call_minutes"])),
        ("Temperature Range", lambda m: f'{m["temperature_range_f"]:.1f}°F'),
        ("Total Conditioning Calls", lambda m: str(m["conditioning_calls"])),
    ]
    first_width = max(len("Metric"), *(len(label) for label, _ in rows))
    scenario_widths = [max(len(name), 12) for name, _ in scenarios]
    header = f'{"Metric":<{first_width}}  ' + '  '.join(
        f"{name:>{width}}" for (name, _), width in zip(scenarios, scenario_widths)
    )
    separator = "-" * len(header)
    lines = ["THERMOSTAT PERFORMANCE SUMMARY", "Measurement window: T0 to T+24h", "", header, separator]
    for label, formatter in rows:
        values = [formatter(metrics) for _, metrics in scenarios]
        lines.append(
            f"{label:<{first_width}}  " + "  ".join(
                f"{value:>{width}}" for value, width in zip(values, scenario_widths)
            )
        )
    return "\n".join(lines)


def create_run_archive(
    artifact_paths: list[Path],
    project_root: Path,
    performance_summary: str,
) -> Path:
    """Bundle this run's plots, logs, configuration, and summary in output/."""
    output_directory = project_root / "output"
    output_directory.mkdir(parents=True, exist_ok=True)
    run_time = datetime.now().astimezone()
    timestamp = run_time.strftime("%y%m%d-%H%M%S")
    archive_path = output_directory / f"thermostat-simulation_{timestamp}.zip"
    collision_index = 1
    while archive_path.exists():
        archive_path = output_directory / (
            f"thermostat-simulation_{timestamp}-{collision_index:02d}.zip"
        )
        collision_index += 1

    manifest = {
        "created_at": run_time.isoformat(timespec="seconds"),
        "archive": archive_path.name,
        "artifacts": [],
        "configuration_files": ["config/config.toml", "config/thermostat.toml", "config/house.toml", "config/environment.toml"],
    }

    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in artifact_paths:
            path = Path(path)
            if not path.is_file():
                continue
            try:
                arcname = path.relative_to(project_root).as_posix()
            except ValueError:
                arcname = f"artifacts/{path.name}"
            archive.write(path, arcname)
            manifest["artifacts"].append(arcname)

        for filename in ("config.toml", "thermostat.toml", "house.toml", "environment.toml"):
            source = project_root / filename
            if source.is_file():
                archive.write(source, f"config/{filename}")

        archive.writestr("performance_summary.txt", performance_summary + "\n")
        archive.writestr(
            "run_manifest.json",
            json.dumps(manifest, indent=2) + "\n",
        )

    return archive_path
