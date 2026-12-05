
# main.py
import numpy as np
import matplotlib.pyplot as plt

from config import load_plot_config
from thermostat import PredictiveThermostat
from house import House
import environments


def execute_simulation_suite(
    env_instance,
    filename,
    title_text,
    start_temp,
    plot_config
):
    house = House(start_temp=start_temp)
    thermostat = PredictiveThermostat(target_setpoint=72.0)

    monitored_core = []
    monitored_south = []
    monitored_north = []
    monitored_average = []

    monitored_outdoor_temp = []
    monitored_relay_actions = []
    monitored_passive_rates = []

    for minute in range(env_instance.total_minutes):
        current_env = env_instance.get_conditions(minute)
        current_forecast = env_instance.get_12h_forecast(minute)

        # Ingest multi-sensor array dictionary from the house nodes
        zone_readings = house.zone_temps

        # Thermostat processes the loop and handles the fractional data ingestion internally
        relay_cmd, passive_rate, calculated_avg = thermostat.process_control_loop(
            minute, zone_readings, current_forecast
        )
        updated_zones = house.update_physics(current_env, relay_cmd)

        # Track logging metrics
        monitored_core.append(updated_zones["core"])
        monitored_south.append(updated_zones["south_bedroom"])
        monitored_north.append(updated_zones["north_bedroom"])
        monitored_average.append(calculated_avg)

        monitored_outdoor_temp.append(current_env["outdoor_temp"])
        monitored_relay_actions.append(relay_cmd)
        monitored_passive_rates.append(passive_rate * 60.0)

    # Time-Shifted Plotting Harness (-12h to +36h)
    time_hours = (np.arange(0, env_instance.total_minutes) - 720) / 60
    fig, (ax1, ax2, ax3) = plt.subplots(
        3,
        1,
        figsize=(12, 11),
        sharex=True,
        gridspec_kw={'height_ratios': [3, 1.2, 1.2]}
    )

    # Top Pane
    ax1.plot(time_hours, monitored_outdoor_temp, label="Outdoor Weather", color="#e67e22", linestyle="--", alpha=0.5)
    ax1.plot(time_hours, monitored_core, label="Core Living Area", color="#2c3e50", alpha=0.4)
    ax1.plot(time_hours, monitored_south, label="South Bed (Solar Heavy)", color="#e74c3c", alpha=0.4)
    ax1.plot(time_hours, monitored_north, label="North Bed (Draft Heavy)", color="#2980b9", alpha=0.4)
    ax1.plot(time_hours, monitored_average, label="Thermostat Calculated Blend", color="#27ae60", linewidth=2.5)
    ax1.axhline(y=72.0, color="#27ae60", linestyle=":", label="Single Setpoint Line")
    ax1.set_ylabel("Temperature (°F)")
    ax1.set_title(title_text, fontweight='bold', fontsize=13)
    ax1.legend(loc="upper right")
    ax1.grid(True, alpha=0.3)
    ax1.axvline(x=0.0, color="#d35400", linestyle="-", linewidth=2)
    ax1.axvspan(-12, 0, color='#e74c3c', alpha=0.1)

    # Center Pane
    ax2.plot(time_hours, monitored_passive_rates, label="Thermostat Passive Shift Speed", color="#1abc9c", linewidth=1.8)
    ax2.axhline(y=0.0, color="#7f8c8d", linestyle="-", linewidth=1)
    ax2.axvline(x=0.0, color="#d35400", linestyle="-", linewidth=2)
    ax2.axvspan(-12, 0, color='#e74c3c', alpha=0.1)
    ax2.set_ylabel("Rate (°F / Hour)")
    ax2.grid(True, alpha=0.3)

    # Bottom Pane (With 4-State Relay Mapping: COOL, IDLE, HEAT, FAN)
    ax3.plot(time_hours, monitored_relay_actions, color="#8e44ad", linewidth=1.5, drawstyle="steps-mid")
    ax3.set_yticks([-1, 0, 1, 2])
    ax3.set_yticklabels(["COOL", "IDLE", "HEAT", "FAN"])
    ax3.axvline(x=0.0, color="#d35400", linestyle="-", linewidth=2)
    ax3.axvspan(-12, 0, color='#e74c3c', alpha=0.1)
    ax3.set_ylabel("Relay State")
    ax3.set_xlabel("Relative Timeline Hours (0h = Target Day Start)")
    ax3.set_xlim(-12, 36)
    ax3.grid(True, alpha=0.3)

    plt.tight_layout()

    # Save plot if enabled in config.toml
    if plot_config.save_plots:
        plot_config.output_directory.mkdir(parents=True, exist_ok=True)
        output_path = plot_config.output_directory / filename
        fig.savefig(output_path, dpi=plot_config.dpi)
        print(f"Plot saved: {output_path}")

    # Display plot if enabled in config.toml
    #if plot_config.show_plots:
    #    plt.show(block=False)
    #    plt.pause(0.1)

    #plt.close(fig)


# --- BATCH SIMULATION SUITE RUNNER ---
if __name__ == "__main__":
    plot_config = load_plot_config()

    print("Initializing Multi-Scenario Testing Suite...")

    # Day 1: Florida Shoulder
    execute_simulation_suite(
        environments.FloridaShoulderEnvironment(),
        "sim_1_multisensor_shoulder.png",
        "Scenario 1: Symmetrical Mode - Multi-Sensor Ingestion Layer (Florida Shoulder)",
        start_temp=72.0,
        plot_config=plot_config
    )

    # Day 2: Summer Burn
    execute_simulation_suite(
        environments.SummerBurnEnvironment(),
        "sim_2_multisensor_summer.png",
        "Scenario 2: Symmetrical Mode - Multi-Sensor Ingestion Layer (Summer Burn)",
        start_temp=74.0,
        plot_config=plot_config
    )

    # Day 3: Winter Dip
    execute_simulation_suite(
        environments.WinterDipEnvironment(),
        "sim_3_multisensor_winter.png",
        "Scenario 3: Symmetrical Mode - Multi-Sensor Ingestion Layer (Winter Dip)",
        start_temp=70.0,
        plot_config=plot_config
    )

    if plot_config.show_plots:
        plt.show()

    print("\nSuite complete! All three comparative seasonal profiles are ready for review.")
