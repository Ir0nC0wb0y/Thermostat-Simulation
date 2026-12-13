# Thermostat Simulation

A Python simulation of a residential house and a single-setpoint automatic-cutover thermostat. The project models room and attic temperatures, envelope heat transfer, internal gains, solar gains, and HVAC operation.

## Requirements

- Windows with PowerShell (the commands below use PowerShell syntax)
- Python 3.11 or newer
- Git is optional if you download the project as a ZIP

The runtime dependencies are listed in `requirements.txt` (`numpy` and `matplotlib`). The test suite uses `pytest`.

## Project setup (Windows / VS Code)

1. Install Python from [python.org](https://www.python.org/downloads/) if it is not already installed. During installation, enable the option to add Python to PATH when available.
2. Download or clone this repository, then open the project folder in VS Code. The project root is the folder containing `requirements.txt`, `config.toml`, and `house.toml`.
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

The simulation reads general run settings and environment scenarios from `config.toml`, thermostat behavior and Smart-mode parameters from `thermostat.toml`, and house geometry from `house.toml`. Review these files before running to select the thermostat mode, setpoints, environment scenarios, house properties, and output options.

By default, plots and detailed CSV logs are written beneath `output/`. If run archiving is enabled in `config.toml`, the run's plots, logs, and configuration files are also bundled into a timestamped ZIP archive.

### Thermostat modes

The available modes are configured in `[thermostat]` in `thermostat.toml`:

- `off` — no heating, cooling, or fan
- `fan_only` — continuous fan without temperature control
- `cool` — cooling control
- `heat` — heating control
- `auto` — automatic changeover between separate heating and cooling setpoints
- `smart` — predictive single-setpoint control

Setpoints required by each mode are documented in the comments in `thermostat.toml`.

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
measurement interval. Passive, heating, and cooling observations are stored in
separate time-stamped buckets. Only observations younger than that signal's
configured maximum age contribute to its rate; inactive minutes are not added
as zeroes. If a bucket has no observations within its age limit, the plotted
trace has a gap (and the corresponding CSV rate cell is blank), rather than
showing a stale value or a measured zero.

The three maximum observation ages are independently configurable in the
`[smart]` section of `thermostat.toml`:

```toml
[smart]
passive_rate_max_age_minutes = 45
heating_rate_max_age_minutes = 60
cooling_rate_max_age_minutes = 60
```

The CSV also records the blended thermostat temperature change and the relay
state associated with that interval, so the measured rate history can be
reconstructed and audited.
