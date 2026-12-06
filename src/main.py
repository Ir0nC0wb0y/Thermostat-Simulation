"""Simulation runner for the configurable multi-zone house model."""

from __future__ import annotations

import numpy as np
import matplotlib.pyplot as plt

from .config import load_config
from .thermostat import PredictiveThermostat
from .house import House
from . import environments


def _celsius_to_fahrenheit(value: float) -> float:
    return value * 9.0 / 5.0 + 32.0


def _configured_target_f(thermostat_config) -> float:
    """Choose a single target for the existing single-setpoint controller."""

    if thermostat_config.smart_setpoint_c is not None:
        target_c = thermostat_config.smart_setpoint_c
    elif (
        thermostat_config.heat_setpoint_c is not None
        and thermostat_config.cool_setpoint_c is not None
    ):
        target_c = (
            thermostat_config.heat_setpoint_c
            + thermostat_config.cool_setpoint_c
        ) / 2.0
    elif thermostat_config.heat_setpoint_c is not None:
        target_c = thermostat_config.heat_setpoint_c
    elif thermostat_config.cool_setpoint_c is not None:
        target_c = thermostat_config.cool_setpoint_c
    else:
        # fan_only has no temperature target; retain the former runner's
        # nominal 72°F target until a fan-only control strategy is implemented.
        target_c = (72.0 - 32.0) * 5.0 / 9.0

    return _celsius_to_fahrenheit(target_c)


def _build_sensor_weights(simulation_config) -> dict[str, float]:
    """Use the thermostat's built-in sensor plus configured room sensors."""

    weights = {
        simulation_config.house.thermostat_location.room: 1.0
    }
    for room_name in simulation_config.thermostat.sensors:
        if room_name in weights:
            raise ValueError(
                "The thermostat's built-in sensor room must not also appear "
                "in thermostat.sensors."
            )
        weights[room_name] = 0.6
    return weights


def execute_simulation_suite(
    env_instance,
    filename,
    title_text,
    start_temp,
    simulation_config,
):
    house = House(
        simulation_config.house,
        start_temp=start_temp,
    )
    thermostat = PredictiveThermostat(
        target_setpoint=_configured_target_f(simulation_config.thermostat),
        sensor_weights=_build_sensor_weights(simulation_config),
    )

    monitored_zones = {
        name: [] for name in house.zone_temps
    }
    monitored_average = []
    monitored_outdoor_temp = []
    monitored_relay_actions = []
    monitored_passive_rates = []

    for minute in range(env_instance.total_minutes):
        current_env = env_instance.get_conditions(minute)
        current_forecast = env_instance.get_12h_forecast(minute)

        # Only configured thermostat sensors are passed to the controller.
        zone_readings = {
            name: house.zone_temps[name]
            for name in thermostat.sensor_weights
        }

        relay_cmd, passive_rate, calculated_avg = thermostat.process_control_loop(
            minute,
            zone_readings,
            current_forecast,
        )
        updated_zones = house.update_physics(current_env, relay_cmd)

        for name, temperature in updated_zones.items():
            monitored_zones[name].append(temperature)

        monitored_average.append(calculated_avg)
        monitored_outdoor_temp.append(current_env["outdoor_temp"])
        monitored_relay_actions.append(relay_cmd)
        monitored_passive_rates.append(passive_rate * 60.0)

    # Time-shifted plotting harness (-12h to +36h).
    time_hours = (np.arange(0, env_instance.total_minutes) - 720) / 60
    fig, (ax1, ax2, ax3) = plt.subplots(
        3,
        1,
        figsize=(12, 11),
        sharex=True,
        gridspec_kw={"height_ratios": [3, 1.2, 1.2]},
    )

    ax1.plot(
        time_hours,
        monitored_outdoor_temp,
        label="Outdoor Weather",
        color="#e67e22",
        linestyle="--",
        alpha=0.6,
    )

    for name, temperatures in monitored_zones.items():
        label = name.replace("_", " ").title()
        ax1.plot(time_hours, temperatures, label=label, alpha=0.65)

    target_f = _configured_target_f(simulation_config.thermostat)
    ax1.plot(
        time_hours,
        monitored_average,
        label="Thermostat Sensor Blend",
        color="#27ae60",
        linewidth=2.5,
    )
    ax1.axhline(
        y=target_f,
        color="#27ae60",
        linestyle=":",
        label=f"Target ({target_f:.1f}°F)",
    )
    ax1.set_ylabel("Temperature (°F)")
    ax1.set_title(title_text, fontweight="bold", fontsize=13)
    ax1.legend(loc="upper right", fontsize="small")
    ax1.grid(True, alpha=0.3)
    ax1.axvline(x=0.0, color="#d35400", linestyle="-", linewidth=2)
    ax1.axvspan(-12, 0, color="#e74c3c", alpha=0.1)

    ax2.plot(
        time_hours,
        monitored_passive_rates,
        label="Thermostat Temperature Trend",
        color="#1abc9c",
        linewidth=1.8,
    )
    ax2.axhline(y=0.0, color="#7f8c8d", linestyle="-", linewidth=1)
    ax2.axvline(x=0.0, color="#d35400", linestyle="-", linewidth=2)
    ax2.axvspan(-12, 0, color="#e74c3c", alpha=0.1)
    ax2.set_ylabel("Rate (°F / Hour)")
    ax2.grid(True, alpha=0.3)

    ax3.plot(
        time_hours,
        monitored_relay_actions,
        color="#8e44ad",
        linewidth=1.5,
        drawstyle="steps-mid",
    )
    ax3.set_yticks([-1, 0, 1, 2])
    ax3.set_yticklabels(["COOL", "IDLE", "HEAT", "FAN"])
    ax3.axvline(x=0.0, color="#d35400", linestyle="-", linewidth=2)
    ax3.axvspan(-12, 0, color="#e74c3c", alpha=0.1)
    ax3.set_ylabel("Relay State")
    ax3.set_xlabel("Relative Timeline Hours (0h = Target Day Start)")
    ax3.set_xlim(-12, 36)
    ax3.grid(True, alpha=0.3)

    plt.tight_layout()

    plot_config = simulation_config.plotting
    if plot_config.save_plots:
        plot_config.output_directory.mkdir(parents=True, exist_ok=True)
        output_path = plot_config.output_directory / filename
        fig.savefig(output_path, dpi=plot_config.dpi)
        print(f"Plot saved: {output_path}")

    return fig


if __name__ == "__main__":
    simulation_config = load_config()

    print("Initializing configurable multi-zone simulation suite...")
    print(
        f"Foundation: {House(simulation_config.house).foundation_type}; "
        f"conditioned area: {simulation_config.house.conditioned_area_m2:.1f} m²"
    )

    scenarios = [
        (
            environments.FloridaShoulderEnvironment(),
            "sim_1_multisensor_shoulder.png",
            "Scenario 1: Florida Shoulder",
            72.0,
        ),
        (
            environments.SummerBurnEnvironment(),
            "sim_2_multisensor_summer.png",
            "Scenario 2: Summer Burn",
            74.0,
        ),
        (
            environments.WinterDipEnvironment(),
            "sim_3_multisensor_winter.png",
            "Scenario 3: Winter Dip",
            70.0,
        ),
    ]

    for environment, filename, title, start_temp in scenarios:
        execute_simulation_suite(
            environment,
            filename,
            title,
            start_temp,
            simulation_config,
        )

    if simulation_config.plotting.show_plots:
        plt.show()
    else:
        plt.close("all")

    print("\nSimulation suite complete.")
