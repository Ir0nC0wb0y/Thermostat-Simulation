"""CSV simulation logging and target-day thermostat performance metrics."""

from __future__ import annotations

import csv
from pathlib import Path


RELAY_LABELS = {-1: "COOL", 0: "IDLE", 1: "HEAT", 2: "FAN_ONLY"}
TARGET_START_MINUTE = 12 * 60
TARGET_END_MINUTE = TARGET_START_MINUTE + 24 * 60


def _duration(minutes: int) -> str:
    hours, remainder = divmod(int(minutes), 60)
    return f"{hours:02d}:{remainder:02d}"


def write_scenario_log(
    output_directory: Path,
    filename: str,
    time_hours: list[float],
    outdoor_temperatures: list[float],
    solar_loads: list[float],
    temperature_trends: list[float],
    room_temperatures: dict[str, list[float]],
    thermostat_temperatures: list[float],
    requested_states: list[int],
    actual_states: list[int],
    equipment_reasons: list[str],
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
        "thermostat_temperature_f",
        "thermostat_temperature_trend_f_per_hour",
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
                "thermostat_temperature_f": f"{thermostat_temperatures[index]:.3f}",
                "thermostat_temperature_trend_f_per_hour": f"{temperature_trends[index]:.3f}",
                "requested_relay_state": requested_states[index],
                "requested_relay_label": RELAY_LABELS[requested_states[index]],
                "actual_relay_state": actual_states[index],
                "actual_relay_label": RELAY_LABELS[actual_states[index]],
                "equipment_reason": equipment_reasons[index],
            }
            for name in room_names:
                row[f"room_{name}_temperature_f"] = f"{room_temperatures[name][index]:.3f}"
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

    active_minutes = sum(state in (-1, 1) for state in states)
    fan_minutes = sum(state == 2 for state in states)
    calls: list[int] = []
    current_state = 0
    duration = 0
    for state in states:
        if state in (-1, 1):
            if state != current_state:
                if duration:
                    calls.append(duration)
                current_state = state
                duration = 1
            else:
                duration += 1
        else:
            if duration:
                calls.append(duration)
            current_state = 0
            duration = 0
    if duration:
        calls.append(duration)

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
