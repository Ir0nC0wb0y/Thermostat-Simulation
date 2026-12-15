# Thermostat Simulation

A Python simulation of a residential house and a single-setpoint automatic-cutover thermostat. The project models room and attic temperatures, envelope heat transfer, internal gains, solar gains, and HVAC operation.

## Requirements

- Windows with PowerShell (the commands below use PowerShell syntax)
- Python 3.11 or newer
- Git is optional if you download the project as a ZIP

The runtime dependencies are listed in `requirements.txt` (`numpy` and `matplotlib`). The test suite uses `pytest`.

## Project setup (Windows / VS Code)

1. Install Python from [python.org](https://www.python.org/downloads/) if it is not already installed. During installation, enable the option to add Python to PATH when available.
2. Download or clone this repository, then open the project folder in VS Code. The project root is the folder containing `requirements.txt`, `config.toml`, `environment.toml`, `thermostat.toml`, and `house.toml`.
3. Open a VS Code terminal (**Terminal → New Terminal**) and make sure it is running PowerShell in the project root.
4. Create a virtual environment:

   ```powershell
   py -m venv .venv
   ```

5. Activate it:

   ```powershell
   .venv\Scripts\Activate.ps1
   ```

   If PowerShell blocks activation because script execution is disabled, allow scripts for this terminal session only, then activate again:

   ```powershell
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
   .venv\Scripts\Activate.ps1
   ```

6. Install the dependencies:

   ```powershell
   python -m pip install --upgrade pip
   python -m pip install -r requirements.txt
   ```

7. (Optional) Install the test dependency:

   ```powershell
   python -m pip install pytest
   ```

In VS Code, select the `.venv` interpreter if it is not selected automatically: press `Ctrl+Shift+P`, choose **Python: Select Interpreter**, and select the interpreter inside `.venv`.

## Running the simulation

Run commands from the project root with the virtual environment activated:

```powershell
py -m src.main
```

The simulation reads general run and output settings from `config.toml`, actual environment scenarios from `environment.toml`, thermostat behavior and measurement settings from `thermostat.toml`, and house geometry and physics settings from `house.toml`. Review these files before running to select the thermostat mode, setpoints, environment scenarios, house properties, and output options. In `environment.toml`, each scenario specifies intuitive daily minimum/maximum outdoor temperatures and their times, along with solar intensity and daylight. The `[environment.forecast]` section configures forecast error bounds, current-condition sampling cadence, forecast refresh cadence, and the random seed. Current outdoor observation sensor error is configured separately in `[environment.current_conditions_sensor]`.

By default, plots and detailed CSV logs are written beneath `output/`. If run archiving is enabled in `config.toml`, the run's plots, logs, configuration files, performance summary, and run manifest are bundled into a timestamped ZIP archive. The normal console output shows scenario progress and artifact paths. To also print house geometry diagnostics in PowerShell, run:

```powershell
$env:THERMOSTAT_VERBOSE = "1"
py -m src.main
```

For a normal run, simply use `py -m src.main`.

### Thermostat modes

The active mode is selected with `active_mode` in `[thermostat]` in
`thermostat.toml`. Each mode has its own configuration table, allowing each
mode to retain its own setpoints and future mode-specific settings:

- `off` — no heating, cooling, or fan
- `fan_only` — continuous fan without temperature control
- `cool` — cooling control
- `heat` — heating control
- `auto` — automatic changeover between separate heating and cooling setpoints
- `smart` — predictive single-setpoint control

For example, `heat` and `cool` use `setpoint_f`; `auto` uses
`heat_setpoint_f` and `cool_setpoint_f`; and `smart` uses `setpoint_f`.

Equipment timing constraints are configured under `[thermostat.equipment]`.
`fan_on_delay` runs the fan before a requested heating/cooling call begins;
`fan_off_delay` keeps it running after conditioning ends. Both default to zero.


## Passive heat-flow diagnostics

Run these commands from the project root to examine passive heat transfer with warm or cold outdoor conditions:

```powershell
python -m scripts.diagnose_passive_heat_flow --direction warm
python -m scripts.diagnose_passive_heat_flow --direction cold
```

The diagnostic accepts additional options; use `--help` to see them:

```powershell
python -m scripts.diagnose_passive_heat_flow --help
```

The diagnostic CSV includes an initial-state sample at minute 0 and one sample after every completed time step, including the final duration.

## Running tests

With the virtual environment activated and `pytest` installed, run the test suite from the project root:

```powershell
python -m pytest -q
```

## Deactivating the virtual environment

When finished, deactivate the environment:

```powershell
deactivate
```

To resume work later, open a terminal in the project root and activate it again with `.venv\Scripts\Activate.ps1`.

### Measured thermostat temperature-rate history

The center plot uses one-minute changes in the blended thermostat temperature.
Each change is attributed to the relay state that was active during that
measurement interval. Passive, heating, and cooling observations are kept in
separate timestamped buckets. Inactive minutes are not inserted as zeroes.

Rate averaging windows determine which observations contribute to each
calculated rate. Heating and cooling also have a maximum observation age, which
controls how long observations remain retained/eligible. If no observations
remain in the averaging window, the plotted trace has a gap (and the
corresponding CSV rate cell is blank), rather than showing a stale value or a
measured zero. Passive observations use their averaging window as their age
limit.

These mode-independent measurement settings live under
`[thermostat.measurements.rates]` in `thermostat.toml`:

```toml
[thermostat.measurements.rates]
passive_average_minutes = 45
heating_average_minutes = 60
heating_max_age_minutes = 180
cooling_average_minutes = 60
cooling_max_age_minutes = 180
```

The estimator runs in every thermostat mode. Its current values are exposed on the thermostat as `thermostat.temperature_rates` (`passive_f_per_hour`, `heating_f_per_hour`, and `cooling_f_per_hour`), so plotting, logging, and control algorithms consume the same measurements. Smart mode can consume these measurements through the same interface when its control logic is next updated; its existing control calculation is intentionally unchanged in this refactor.\n\nThe CSV also records the blended thermostat temperature change and the relay
state associated with that interval, so the measured rate history can be
reconstructed and audited.
