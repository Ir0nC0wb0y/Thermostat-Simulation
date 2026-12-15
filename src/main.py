"""Simulation runner for the configurable multi-zone house model."""

from __future__ import annotations

import numpy as np
import matplotlib.pyplot as plt

from .config import load_config
from .thermostat import Thermostat
from .thermostat_sensors import IdealSensorProvider
from .thermostat_measurements import MeasurementSystem, TemperatureRateEstimator
from .house import House
from . import environments
from .forecast import SimulationWeatherProvider
from .diagnostics import (
    calculate_performance_metrics,
    format_performance_summary,
    write_scenario_log,
    create_run_archive,
    calculate_temperature_rate_signals,
)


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
    initial_outdoor_temp = float(env_instance.get_conditions(0)["outdoor_temp"])
    house = House(
        simulation_config.house,
        start_temp=start_temp,
        start_attic_temp=initial_outdoor_temp,
    )
    thermostat_config = simulation_config.thermostat
    sensor_weights = _build_sensor_weights(simulation_config)
    sensor_provider = IdealSensorProvider(tuple(sensor_weights))
    measurement_config = simulation_config.measurements
    measurement_system = MeasurementSystem(
        sensor_provider=sensor_provider,
        sensor_weights=sensor_weights,
        estimator=TemperatureRateEstimator(
            passive_average_minutes=measurement_config.passive_average_minutes,
            heating_average_minutes=measurement_config.heating_average_minutes,
            heating_max_age_minutes=measurement_config.heating_max_age_minutes,
            cooling_average_minutes=measurement_config.cooling_average_minutes,
            cooling_max_age_minutes=measurement_config.cooling_max_age_minutes,
        ),
        acquisition_interval_minutes=measurement_config.acquisition_interval_minutes,
    )
    thermostat = Thermostat(
        mode=thermostat_config.mode,
        sensor_weights=sensor_weights,
        switching_differential_f=(
            thermostat_config.switching_differential_c * 9.0 / 5.0
        ),
        heat_setpoint_f=(
            _celsius_to_fahrenheit(thermostat_config.heat_setpoint_c)
            if thermostat_config.heat_setpoint_c is not None else None
        ),
        cool_setpoint_f=(
            _celsius_to_fahrenheit(thermostat_config.cool_setpoint_c)
            if thermostat_config.cool_setpoint_c is not None else None
        ),
        smart_setpoint_f=(
            _celsius_to_fahrenheit(thermostat_config.smart_setpoint_c)
            if thermostat_config.smart_setpoint_c is not None else None
        ),
        equipment_config=thermostat_config.equipment,
    )

    monitored_zones = {
        name: [] for name in house.zone_temps
    }
    monitored_average = []
    monitored_passive_rates = []
    monitored_heating_rates = []
    monitored_cooling_rates = []
    monitored_outdoor_temp = []
    monitored_solar_load = []
    monitored_relay_actions = []
    monitored_requested_actions = []
    monitored_equipment_reasons = []
    monitored_internal_gains = []
    monitored_attic_temp = []
    monitored_attic_nodes = {name: [] for name in house.attic_temps_f}
    monitored_slab_temp = []
    monitored_attic_to_ceiling = []
    monitored_wall_solar_by_zone = {name: [] for name in house.zone_temps}
    monitored_room_flux_by_zone = {name: [] for name in house.zone_temps}

    weather_provider = SimulationWeatherProvider(
        env_instance, simulation_config.environment.forecast
    )
    for minute in range(env_instance.total_minutes):
        current_env = env_instance.get_conditions(minute)
        current_conditions, weather_forecast = weather_provider.update(minute)
        # Compatibility adapter for the not-yet-refactored legacy Smart mode.
        current_forecast = weather_forecast.legacy_temperature_minutes()

        # Only configured thermostat sensors are passed to the controller.
        zone_readings = {
            name: house.zone_temps[name]
            for name in thermostat.sensor_weights
        }

        measurements = measurement_system.acquire(
            house.zone_temps, minute, thermostat.actual_state
        )
        relay_cmd, passive_rate, calculated_avg, requested_cmd = thermostat.process_control_loop(
            minute,
            None,
            current_forecast,
            measurements_snapshot=measurements,
            current_conditions=current_conditions,
        )
        current_env["minute"] = minute
        updated_zones = house.update_physics(current_env, relay_cmd)
        monitored_internal_gains.append(house.last_internal_gains_w)
        monitored_attic_temp.append(house.attic_temp_f)
        monitored_slab_temp.append(house.slab_temp_f)
        for attic_name, attic_temp in house.attic_temps_f.items():
            monitored_attic_nodes[attic_name].append(attic_temp)
        monitored_attic_to_ceiling.append(house.last_attic_to_ceiling_w)
        for name in house.zone_temps:
            monitored_wall_solar_by_zone[name].append(house.last_wall_solar_by_zone.get(name, 0.0))
            monitored_room_flux_by_zone[name].append(house.last_room_flux_by_zone.get(name, 0.0))

        for name, temperature in updated_zones.items():
            monitored_zones[name].append(temperature)

        monitored_average.append(calculated_avg)
        rates = thermostat.temperature_rates
        monitored_passive_rates.append(
            rates.passive_f_per_hour if rates.passive_f_per_hour is not None else np.nan
        )
        monitored_heating_rates.append(
            rates.heating_f_per_hour if rates.heating_f_per_hour is not None else np.nan
        )
        monitored_cooling_rates.append(
            rates.cooling_f_per_hour if rates.cooling_f_per_hour is not None else np.nan
        )
        monitored_outdoor_temp.append(current_env["outdoor_temp"])
        monitored_solar_load.append(house.last_solar_gains_w)
        monitored_relay_actions.append(relay_cmd)
        monitored_requested_actions.append(requested_cmd)
        monitored_equipment_reasons.append(thermostat.equipment.last_reason)


    # Time-shifted simulation timeline (-12h to +36h); each sample represents
    # the minute beginning at that timestamp.
    time_hours = (np.arange(0, env_instance.total_minutes) - 720) / 60

    artifact_paths = []

    log_config = simulation_config.logging
    if log_config.save_logs:
        scenario_slug = "_".join(
            title_text.lower().replace(":", "").replace(",", "").split()
        )
        differential_f = thermostat_config.switching_differential_c * 9.0 / 5.0
        log_filename = (
            f"{scenario_slug}_{thermostat_config.mode}_"
            f"{differential_f:g}F.csv"
        )
        log_path = write_scenario_log(
            log_config.output_directory,
            log_filename,
            time_hours.tolist(),
            monitored_outdoor_temp,
            monitored_solar_load,
            monitored_passive_rates,
            monitored_heating_rates,
            monitored_cooling_rates,
            monitored_zones,
            monitored_average,
            monitored_requested_actions,
            monitored_relay_actions,
            monitored_equipment_reasons,
            monitored_internal_gains,
            monitored_attic_temp,
            monitored_attic_to_ceiling,
            monitored_wall_solar_by_zone,
            monitored_room_flux_by_zone,
            [house.last_attic_solar_gain_w] * len(time_hours),
            attic_node_temperatures=monitored_attic_nodes,
            slab_temperatures=monitored_slab_temp,
        )
        try:
            display_path = log_path.relative_to(simulation_config.project_root)
        except ValueError:
            display_path = log_path
        print(f"  Log:  {display_path}")
        artifact_paths.append(log_path)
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

    ax1.plot(time_hours, monitored_slab_temp, label="Slab", linewidth=1.5, linestyle="--", alpha=0.8)
    for name, temperatures in monitored_attic_nodes.items():
        label = name.replace("_", " ").title()
        ax1.plot(time_hours, temperatures, label=label, linewidth=1.7, linestyle="-." )

    thermostat_cfg = simulation_config.thermostat
    mode = thermostat_cfg.mode

    # The sensor blend is useful context in every mode, including off/fan_only.
    ax1.plot(
        time_hours,
        monitored_average,
        label="Thermostat Sensor Blend",
        color="#27ae60",
        linewidth=2.5,
    )

    # Plot only the setpoints that actually govern the selected mode.
    if mode == "heat":
        heat_f = _celsius_to_fahrenheit(thermostat_cfg.heat_setpoint_c)
        ax1.axhline(heat_f, color="#e74c3c", linestyle=":", label=f"Heat Setpoint ({heat_f:.1f}°F)")
        mode_detail = f"Heat: {heat_f:.1f}°F · Hysteresis: {thermostat_cfg.switching_differential_c * 9.0 / 5.0:.1f}°F"
    elif mode == "cool":
        cool_f = _celsius_to_fahrenheit(thermostat_cfg.cool_setpoint_c)
        ax1.axhline(cool_f, color="#3498db", linestyle=":", label=f"Cool Setpoint ({cool_f:.1f}°F)")
        mode_detail = f"Cool: {cool_f:.1f}°F · Hysteresis: {thermostat_cfg.switching_differential_c * 9.0 / 5.0:.1f}°F"
    elif mode == "auto":
        heat_f = _celsius_to_fahrenheit(thermostat_cfg.heat_setpoint_c)
        cool_f = _celsius_to_fahrenheit(thermostat_cfg.cool_setpoint_c)
        ax1.axhline(heat_f, color="#e74c3c", linestyle=":", label=f"Heat Setpoint ({heat_f:.1f}°F)")
        ax1.axhline(cool_f, color="#3498db", linestyle=":", label=f"Cool Setpoint ({cool_f:.1f}°F)")
        mode_detail = f"Heat: {heat_f:.1f}°F · Cool: {cool_f:.1f}°F · Hysteresis: {thermostat_cfg.switching_differential_c * 9.0 / 5.0:.1f}°F"
    elif mode == "smart":
        target_f = _celsius_to_fahrenheit(thermostat_cfg.smart_setpoint_c)
        ax1.axhline(target_f, color="#27ae60", linestyle=":", label=f"Smart Setpoint ({target_f:.1f}°F)")
        mode_detail = f"Setpoint: {target_f:.1f}°F"
    else:
        mode_detail = "No temperature setpoint"

    plot_title = f"{title_text}, Mode: {mode.upper()}\n{mode_detail}"
    ax1.set_ylabel("Temperature (°F)")
    ax1.set_title(plot_title, fontweight="bold", fontsize=13)
    ax1.legend(loc="upper right", fontsize="small")
    ax1.grid(True, alpha=0.3)
    ax1.axvline(x=0.0, color="#d35400", linestyle="-", linewidth=2)
    ax1.axvspan(-12, 0, color="#e74c3c", alpha=0.1)

    ax2.plot(
        time_hours, monitored_passive_rates,
        label=f"Passive Temperature Rate (avg {simulation_config.measurements.passive_average_minutes} min)", color="#1abc9c", linewidth=1.8,
    )
    ax2.plot(
        time_hours, monitored_heating_rates,
        label=f"Active Heating Rate (avg {simulation_config.measurements.heating_average_minutes} min; max age {simulation_config.measurements.heating_max_age_minutes} min)",
        color="#e74c3c", linewidth=1.6,
    )
    ax2.plot(
        time_hours, monitored_cooling_rates,
        label=f"Active Cooling Rate (avg {simulation_config.measurements.cooling_average_minutes} min; max age {simulation_config.measurements.cooling_max_age_minutes} min)",
        color="#3498db", linewidth=1.6,
    )
    ax2.axhline(y=0.0, color="#7f8c8d", linestyle="-", linewidth=1)
    ax2.axvline(x=0.0, color="#d35400", linestyle="-", linewidth=2)
    ax2.axvspan(-12, 0, color="#e74c3c", alpha=0.1)
    ax2.set_ylabel("Measured Rate (°F / Hour)")
    ax2.legend(loc="upper right", fontsize="small")
    ax2.grid(True, alpha=0.3)

    ax3.plot(
        time_hours,
        monitored_requested_actions,
        color="#7f8c8d",
        linewidth=1.0,
        linestyle=":",
        alpha=0.8,
        drawstyle="steps-mid",
        label="Thermostat Request",
    )
    ax3.plot(
        time_hours,
        monitored_relay_actions,
        color="#8e44ad",
        linewidth=1.7,
        drawstyle="steps-mid",
        label="Actual Equipment State",
    )
    ax3.set_yticks([-1, 0, 1, 2])
    if mode == "off":
        ax3.set_yticklabels(["COOL", "OFF", "HEAT", "FAN"])
        ax3.set_ylim(-1.4, 2.4)
    else:
        ax3.set_yticklabels(["COOL", "IDLE", "HEAT", "FAN"])
    ax3.axvline(x=0.0, color="#d35400", linestyle="-", linewidth=2)
    ax3.axvspan(-12, 0, color="#e74c3c", alpha=0.1)
    ax3.set_ylabel("Relay State")
    ax3.legend(loc="upper right", fontsize="small")
    ax3.set_xlabel("Relative Timeline Hours (0h = Target Day Start)")
    ax3.set_xlim(-12, 36)
    ax3.grid(True, alpha=0.3)

    plt.tight_layout()

    plot_config = simulation_config.plotting
    if plot_config.save_plots:
        plot_config.output_directory.mkdir(parents=True, exist_ok=True)
        output_path = plot_config.output_directory / filename
        fig.savefig(output_path, dpi=plot_config.dpi)
        try:
            display_path = output_path.relative_to(simulation_config.project_root)
        except ValueError:
            display_path = output_path
        print(f"  Plot: {display_path}")
        artifact_paths.append(output_path)

    metrics = calculate_performance_metrics(
        monitored_relay_actions, monitored_average
    )
    return fig, metrics, artifact_paths


if __name__ == "__main__":
    simulation_config = load_config()

    import os
    verbose = os.environ.get("THERMOSTAT_VERBOSE", "").strip().lower() in {"1", "true", "yes", "on"}
    print("Initializing simulation suite...")
    if verbose:
        house_model = House(simulation_config.house)
        floor_areas = {
            floor: sum(area for name, area in house_model.zone_areas_m2.items() if house_model.zone_floors[name] == floor)
            for floor in sorted(set(house_model.zone_floors.values()), key=lambda value: {"basement": 0, "ground": 1, "second": 2, "third": 3}[value])
        }
        print(
            f"Foundation: {house_model.foundation_type}; "
            f"conditioned area: {simulation_config.house.conditioned_area_m2:.1f} m²"
        )
        for floor, area in floor_areas.items():
            print(f"  {floor.title()} floor: {area:.1f} m²")
        print(
            f"  Attic ({house_model.attic_geometry_mode}): {house_model.attic_volume_m3:.1f} m³; "
            f"plan area: {house_model.attic_plan_area_m2:.1f} m²; "
            f"roof area: {house_model.attic_roof_area_m2:.1f} m²; "
            f"rise: {house_model.attic_rise_m:.2f} m"
        )

    environment_config = simulation_config.environment
    environment_classes = {
        "florida_shoulder": environments.FloridaShoulderEnvironment,
        "summer_burn": environments.SummerBurnEnvironment,
        "winter_dip": environments.WinterDipEnvironment,
    }
    scenarios = []
    for scenario_name, scenario_config in environment_config.scenarios.items():
        environment_class = environment_classes.get(scenario_name, environments.Environment)
        scenarios.append((
            environment_class(scenario_config, environment_config.duration_hours),
            scenario_config.plot_filename,
            scenario_config.title,
            scenario_config.start_temp_f,
        ))

    performance_results = []
    run_artifacts = []

    for scenario_index, (environment, filename, title, start_temp) in enumerate(scenarios, start=1):
        print(f"\n[{scenario_index}/{len(scenarios)}] {title.split(': ', 1)[-1]}")
        _, metrics, scenario_artifacts = execute_simulation_suite(
            environment,
            filename,
            title,
            start_temp,
            simulation_config,
        )
        performance_results.append((title.split(": ", 1)[-1], metrics))
        run_artifacts.extend(scenario_artifacts)

    if simulation_config.plotting.show_plots:
        plt.show()
    else:
        plt.close("all")

    summary_text = format_performance_summary(performance_results)
    print("\n" + summary_text)

    if simulation_config.archiving.create_run_archive:
        archive_path = create_run_archive(
            run_artifacts,
            simulation_config.project_root,
            summary_text,
        )
        try:
            display_archive = archive_path.relative_to(simulation_config.project_root)
        except ValueError:
            display_archive = archive_path
        print(f"\nRun archive saved: {display_archive}")
    else:
        print("\nRun archive creation disabled by configuration.")
    print("\nSimulation suite complete.")
