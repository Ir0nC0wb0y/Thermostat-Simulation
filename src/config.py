from dataclasses import dataclass
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pathlib import Path
from typing import Any
import math
import tomllib


# ===========================================================================
# Exceptions
# ===========================================================================

class ConfigError(ValueError):
    """Raised when a configuration file is missing or invalid."""


# ===========================================================================
# Configuration data classes
# ===========================================================================

@dataclass
class PlottingConfig:
    show_plots: bool
    save_plots: bool
    output_directory: Path
    dpi: int


@dataclass
class MeasurementRatesConfig:
    acquisition_interval_minutes: int
    passive_average_minutes: int
    heating_average_minutes: int
    heating_max_age_minutes: int
    cooling_average_minutes: int
    cooling_max_age_minutes: int


@dataclass
class LoggingConfig:
    save_logs: bool
    output_directory: Path


@dataclass
class ArchivingConfig:
    create_run_archive: bool


@dataclass
class EquipmentConfig:
    min_active_time: float
    min_inactive_time: float
    min_fan_time_per_hour: float
    min_fan_time: float
    min_heat_cool_changeover_time: float
    max_cycles_per_hour: int
    fan_on_delay: float
    fan_off_delay: float


@dataclass
class ThermostatConfig:
    mode: str
    heat_setpoint_c: float | None
    cool_setpoint_c: float | None
    smart_setpoint_c: float | None
    switching_differential_c: float
    sensors: tuple[str, ...]
    equipment: EquipmentConfig


@dataclass
class RoomConfig:
    name: str
    floor: str
    area_m2: float
    ceiling_height_m: float
    exposure: tuple[str, ...]
    sensor_height_m: float | None
    direct_roof: bool = False

    @property
    def volume_m3(self) -> float:
        return self.area_m2 * self.ceiling_height_m


@dataclass
class ThermostatLocationConfig:
    room: str
    sensor_height_m: float


@dataclass
class InternalGainSchedule:
    name: str
    start_hour: float
    end_hour: float
    sensible_gain_w: float
    room: str | None


@dataclass
class InternalGainsConfig:
    enabled: bool
    background_load_w: float
    schedules: tuple[InternalGainSchedule, ...]


@dataclass
class SolarConfig:
    enabled: bool
    latitude_deg: float
    longitude_deg: float
    timezone: str
    peak_irradiance_w_m2: float
    absorptivity: float
    inward_gain_fraction: float
    thermal_time_constant_minutes: float
    wall_r_value_si: float
    roof_r_value_si: float


@dataclass
class RoofConfig:
    attic_rise_m: float
    attic_roof_r_value_si: float
    attic_ceiling_r_value_si: float
    direct_roof_r_value_si: float


@dataclass
class HouseConfig:
    furnace_capacity_w: float
    ac_capacity_w: float
    conditioned_area_m2: float
    remainder_area_m2: float
    remainder_area_by_floor_m2: dict[str, float]
    default_ceiling_height_m: float
    default_sensor_height_m: float
    thermostat_location: ThermostatLocationConfig
    rooms: dict[str, RoomConfig]
    internal_gains: InternalGainsConfig
    solar: SolarConfig
    roof: RoofConfig

    @property
    def volume_m3(self) -> float:
        """Total conditioned volume, including the unmodeled area."""

        room_volume = sum(
            room.volume_m3 for room in self.rooms.values()
        )

        remainder_volume = sum(self.remainder_area_by_floor_m2.values()) * self.default_ceiling_height_m

        return room_volume + remainder_volume


@dataclass
class EnvironmentScenarioConfig:
    date: str
    solar_weather_factor: float
    minimum_temperature_f: float
    minimum_temperature_hour: float
    maximum_temperature_f: float
    maximum_temperature_hour: float
    solar_peak_w_m2: float
    solar_start_hour: float
    solar_end_hour: float
    start_temp_f: float
    title: str
    plot_filename: str


@dataclass
class ForecastConfig:
    temperature_mean_offset_max_f: float
    temperature_magnitude_error_max_fraction: float
    temperature_peak_timing_error_max_hours: float
    solar_magnitude_error_max_fraction: float
    uncertainty_growth_max_fraction: float
    cloud_cover_error_max_fraction: float
    current_conditions_interval_minutes: int
    forecast_update_interval_hours: int
    random_seed: int
    temperature_bias_f: float
    temperature_noise_std_f: float
    solar_bias_fraction: float
    solar_noise_std_fraction: float


@dataclass
class EnvironmentConfig:
    duration_hours: float
    scenarios: dict[str, EnvironmentScenarioConfig]
    forecast: ForecastConfig


@dataclass
class SimulationConfig:
    plotting: PlottingConfig
    logging: LoggingConfig
    archiving: ArchivingConfig
    thermostat: ThermostatConfig
    measurements: MeasurementRatesConfig
    house: HouseConfig
    environment: EnvironmentConfig
    project_root: Path


# ===========================================================================
# Unit conversions
# ===========================================================================

def fahrenheit_to_celsius(value: float) -> float:
    return (value - 32.0) * 5.0 / 9.0


def feet_to_meters(value: float) -> float:
    return value * 0.3048


def square_feet_to_square_meters(value: float) -> float:
    return value * 0.09290304


# ===========================================================================
# Validation helpers
# ===========================================================================

def _get_table(data: dict, key: str, location: str) -> dict:
    """Retrieve a required TOML table."""

    value = data.get(key)

    if not isinstance(value, dict):
        raise ConfigError(
            f"Missing or invalid [{location}] table."
        )

    return value


def _required(data: dict, key: str, location: str) -> Any:
    """Retrieve a required configuration option."""

    if key not in data:
        raise ConfigError(
            f"Missing required option '{key}' in [{location}]."
        )

    return data[key]


def _string(value: Any, name: str) -> str:
    """Validate a non-empty string."""

    if not isinstance(value, str) or not value.strip():
        raise ConfigError(
            f"'{name}' must be a non-empty string."
        )

    return value.strip()


def _number(value: Any, name: str) -> float:
    """Validate a finite numeric value."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(
            f"'{name}' must be a number."
        )

    result = float(value)

    if not math.isfinite(result):
        raise ConfigError(
            f"'{name}' must be finite."
        )

    return result


def _positive(value: Any, name: str) -> float:
    """Validate a number greater than zero."""

    result = _number(value, name)

    if result <= 0:
        raise ConfigError(
            f"'{name}' must be greater than zero."
        )

    return result


def _nonnegative(value: Any, name: str) -> float:
    """Validate a number greater than or equal to zero."""

    result = _number(value, name)

    if result < 0:
        raise ConfigError(
            f"'{name}' cannot be negative."
        )

    return result


def _boolean(value: Any, name: str) -> bool:
    """Validate a boolean value."""

    if not isinstance(value, bool):
        raise ConfigError(
            f"'{name}' must be true or false."
        )

    return value


def _resolve_path(path: str | Path, project_root: Path) -> Path:
    """Resolve a path relative to the project root."""

    path = Path(path)

    if not path.is_absolute():
        path = project_root / path

    return path.resolve()


# ===========================================================================
# TOML loading
# ===========================================================================

def _load_toml(path: Path, description: str) -> dict:
    """Load and parse a TOML file."""

    try:
        with path.open("rb") as file:
            data = tomllib.load(file)

    except FileNotFoundError:
        raise ConfigError(
            f"Could not find {description}: {path}"
        ) from None

    except IsADirectoryError:
        raise ConfigError(
            f"{description} path points to a directory: {path}"
        ) from None

    except tomllib.TOMLDecodeError as error:
        raise ConfigError(
            f"Invalid TOML in {description} ({path}): {error}"
        ) from error

    return data


# ===========================================================================
# Plotting configuration
# ===========================================================================

def _load_plotting(
    config_data: dict,
    project_root: Path,
) -> PlottingConfig:

    section = _get_table(
        config_data, "plotting", "plotting"
    )

    show_plots = _boolean(
        _required(section, "show_plots", "plotting"),
        "show_plots",
    )

    save_plots = _boolean(
        _required(section, "save_plots", "plotting"),
        "save_plots",
    )

    output_directory = _string(
        _required(section, "output_directory", "plotting"),
        "output_directory",
    )

    dpi = _required(section, "dpi", "plotting")

    if isinstance(dpi, bool) or not isinstance(dpi, int) or dpi <= 0:
        raise ConfigError(
            "'dpi' must be a positive integer."
        )

    return PlottingConfig(
        show_plots=show_plots,
        save_plots=save_plots,
        output_directory=_resolve_path(
            output_directory, project_root
        ),
        dpi=dpi,
    )



# ===========================================================================
# Logging configuration
# ===========================================================================

def _load_logging(config_data: dict, project_root: Path) -> LoggingConfig:
    section = config_data.get("logging", {})
    if not isinstance(section, dict):
        raise ConfigError("logging must be a TOML table.")

    save_logs = _boolean(section.get("save_logs", True), "logging.save_logs")
    output_directory = _string(
        section.get("output_directory", "output/logs"),
        "logging.output_directory",
    )
    return LoggingConfig(
        save_logs=save_logs,
        output_directory=_resolve_path(output_directory, project_root),
    )


# ===========================================================================
# Run archive configuration
# ===========================================================================

def _load_archiving(config_data: dict) -> ArchivingConfig:
    section = config_data.get("archiving", {})
    if not isinstance(section, dict):
        raise ConfigError("archiving must be a TOML table.")

    return ArchivingConfig(
        create_run_archive=_boolean(
            section.get("create_run_archive", True),
            "archiving.create_run_archive",
        ),
    )


# ===========================================================================
# Mode-independent thermostat measurement configuration
# ===========================================================================

def _load_measurements(config_data: dict) -> MeasurementRatesConfig:
    thermostat = _get_table(config_data, "thermostat", "thermostat")
    measurements = _get_table(thermostat, "measurements", "thermostat")
    rates = _get_table(measurements, "rates", "thermostat.measurements")
    values = {
        "acquisition_interval_minutes": measurements.get("acquisition_interval_minutes", 1),
        "passive_average_minutes": rates.get("passive_average_minutes", 45),
        "heating_average_minutes": rates.get("heating_average_minutes", 60),
        "heating_max_age_minutes": rates.get("heating_max_age_minutes", 180),
        "cooling_average_minutes": rates.get("cooling_average_minutes", 60),
        "cooling_max_age_minutes": rates.get("cooling_max_age_minutes", 180),
    }
    for option, value in values.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ConfigError(f"thermostat.measurements.{option} must be a positive integer.")
    for signal in ("heating", "cooling"):
        if values[f"{signal}_average_minutes"] > values[f"{signal}_max_age_minutes"]:
            raise ConfigError(
                f"{signal}_average_minutes cannot exceed {signal}_max_age_minutes."
            )
    return MeasurementRatesConfig(**values)


# ===========================================================================
# Thermostat configuration
# ===========================================================================

def _load_thermostat(config_data: dict) -> ThermostatConfig:

    section = _get_table(
        config_data, "thermostat", "thermostat"
    )

    mode_data = _get_table(section, "mode", "thermostat")
    mode = _string(
        _required(section, "active_mode", "thermostat"),
        "thermostat.active_mode",
    ).lower()

    valid_modes = {
        "off",
        "fan_only",
        "cool",
        "heat",
        "auto",
        "smart",
    }

    if mode not in valid_modes:
        raise ConfigError(
            f"Invalid thermostat mode '{mode}'. "
            f"Valid modes: {', '.join(sorted(valid_modes))}."
        )

    # Determine which setpoints are required for the selected mode.
    required_setpoints = {
        "off": (),
        "fan_only": (),
        "cool": ("cool_setpoint_f",),
        "heat": ("heat_setpoint_f",),
        "auto": ("heat_setpoint_f", "cool_setpoint_f"),
        "smart": ("smart_setpoint_f",),
    }

    mode_section = mode_data.get(mode, {})
    if not isinstance(mode_section, dict):
        raise ConfigError(f"thermostat.mode.{mode} must be a TOML table.")
    setpoint_names = ("heat_setpoint_f", "cool_setpoint_f", "smart_setpoint_f")
    mode_keys = {
        "heat": {"heat_setpoint_f": "setpoint_f"},
        "cool": {"cool_setpoint_f": "setpoint_f"},
        "auto": {"heat_setpoint_f": "heat_setpoint_f", "cool_setpoint_f": "cool_setpoint_f"},
        "smart": {"smart_setpoint_f": "setpoint_f"},
        "off": {}, "fan_only": {},
    }
    setpoints = {name: None for name in setpoint_names}
    for name, key in mode_keys[mode].items():
        value = _number(_required(mode_section, key, f"thermostat.mode.{mode}"),
                        f"thermostat.mode.{mode}.{key}")
        setpoints[name] = fahrenheit_to_celsius(value)

    # In auto mode, cooling must be set above heating.
    heat = setpoints["heat_setpoint_f"]
    cool = setpoints["cool_setpoint_f"]

    if mode == "auto" and cool <= heat:
        raise ConfigError(
            "In auto mode, cool_setpoint_f must be greater "
            "than heat_setpoint_f."
        )

    # Optional conventional thermostat switching differential. This is the
    # temperature offset beyond the setpoint that initiates a call for heat
    # or cooling. The controller shuts off at the setpoint.
    switching_differential_f = _number(
        section.get("set_point_hysterisis_f", 0.5),
        "thermostat.set_point_hysterisis_f",
    )
    if switching_differential_f <= 0.0:
        raise ConfigError(
            "thermostat.set_point_hysterisis_f must be greater than zero."
        )
    switching_differential_c = switching_differential_f * 5.0 / 9.0

    # Optional equipment/runtime constraints. Zero disables each feature.
    equipment_data = section.get("equipment", {})
    if not isinstance(equipment_data, dict):
        raise ConfigError("thermostat.equipment must be a TOML table.")

    min_active_time = _nonnegative(
        equipment_data.get("min_active_time", 0),
        "thermostat.equipment.min_active_time",
    )
    min_inactive_time = _nonnegative(
        equipment_data.get("min_inactive_time", 0),
        "thermostat.equipment.min_inactive_time",
    )
    min_fan_time_per_hour = _nonnegative(
        equipment_data.get("min_fan_time_per_hour", 0),
        "thermostat.equipment.min_fan_time_per_hour",
    )
    if min_fan_time_per_hour > 60:
        raise ConfigError(
            "thermostat.equipment.min_fan_time_per_hour cannot exceed 60."
        )
    min_fan_time = _nonnegative(
        equipment_data.get("min_fan_time", 0),
        "thermostat.equipment.min_fan_time",
    )
    if min_fan_time > 60:
        raise ConfigError("thermostat.equipment.min_fan_time cannot exceed 60.")
    if min_fan_time_per_hour > 0 and min_fan_time <= 0:
        raise ConfigError(
            "thermostat.equipment.min_fan_time must be greater than zero "
            "when min_fan_time_per_hour is enabled."
        )
    min_heat_cool_changeover_time = _nonnegative(
        equipment_data.get("min_heat_cool_changeover_time", 0),
        "thermostat.equipment.min_heat_cool_changeover_time",
    )
    max_cycles_value = equipment_data.get("max_cycles_per_hour", 0)
    if isinstance(max_cycles_value, bool) or not isinstance(max_cycles_value, int) or max_cycles_value < 0:
        raise ConfigError(
            "thermostat.equipment.max_cycles_per_hour must be a nonnegative integer."
        )
    fan_on_delay = _nonnegative(
        equipment_data.get("fan_on_delay", 0),
        "thermostat.equipment.fan_on_delay",
    )
    fan_off_delay = _nonnegative(
        equipment_data.get("fan_off_delay", 0),
        "thermostat.equipment.fan_off_delay",
    )
    equipment = EquipmentConfig(
        min_active_time=min_active_time,
        min_inactive_time=min_inactive_time,
        min_fan_time_per_hour=min_fan_time_per_hour,
        min_fan_time=min_fan_time,
        min_heat_cool_changeover_time=min_heat_cool_changeover_time,
        max_cycles_per_hour=max_cycles_value,
        fan_on_delay=fan_on_delay,
        fan_off_delay=fan_off_delay,
    )

    # Additional room sensors ingested by the thermostat.
    sensors = _required(
        section, "sensors", "thermostat"
    )

    if not isinstance(sensors, list):
        raise ConfigError(
            "thermostat.sensors must be a list of room names."
        )

    sensors = tuple(
        _string(sensor, "thermostat.sensors entry")
        for sensor in sensors
    )

    if len(sensors) != len(set(sensors)):
        raise ConfigError(
            "thermostat.sensors contains duplicate room names."
        )

    return ThermostatConfig(
        mode=mode,
        heat_setpoint_c=heat,
        cool_setpoint_c=cool,
        smart_setpoint_c=setpoints["smart_setpoint_f"],
        switching_differential_c=switching_differential_c,
        sensors=sensors,
        equipment=equipment,
    )


# ===========================================================================
# House and room configuration
# ===========================================================================

def _load_internal_gains(house: dict, room_names: set[str]) -> InternalGainsConfig:
    section = house.get("internal_gains", {})
    if not isinstance(section, dict):
        raise ConfigError("house.internal_gains must be a TOML table.")
    enabled = _boolean(section.get("enabled", True), "house.internal_gains.enabled")
    background = _nonnegative(section.get("background_load_w", 350.0), "house.internal_gains.background_load_w")
    schedule_data = section.get("schedules", [])
    if not isinstance(schedule_data, list):
        raise ConfigError("house.internal_gains.schedules must be an array of tables.")
    schedules = []
    names = set()
    for index, item in enumerate(schedule_data):
        label = f"house.internal_gains.schedules[{index}]"
        if not isinstance(item, dict):
            raise ConfigError(f"{label} must be a table.")
        name = _string(item.get("name", f"schedule_{index + 1}"), f"{label}.name")
        if name in names:
            raise ConfigError(f"Duplicate internal gain schedule name '{name}'.")
        names.add(name)
        start = _number(_required(item, "start_hour", label), f"{label}.start_hour")
        end = _number(_required(item, "end_hour", label), f"{label}.end_hour")
        if not (0.0 <= start < 24.0 and 0.0 <= end <= 24.0) or start == end:
            raise ConfigError(f"{label} must define a non-empty daily interval within 0-24 hours.")
        gain = _nonnegative(_required(item, "sensible_gain_w", label), f"{label}.sensible_gain_w")
        room = item.get("room")
        if room is not None:
            room = _string(room, f"{label}.room")
            if room not in room_names:
                raise ConfigError(f"{label} references unknown room '{room}'.")
        schedules.append(InternalGainSchedule(name, start, end, gain, room))
    return InternalGainsConfig(enabled, background, tuple(schedules))


def _load_house(
    house_data: dict,
    sensor_rooms: tuple[str, ...],
) -> HouseConfig:

    # All physical house properties, including HVAC equipment,
    # are defined in house.toml.
    house = _get_table(
        house_data, "house", "house"
    )

    # -----------------------------------------------------------------------
    # HVAC equipment
    # -----------------------------------------------------------------------

    furnace_capacity = _nonnegative(
        _required(house, "furnace_capacity_w", "house"),
        "furnace_capacity_w",
    )

    ac_capacity = _nonnegative(
        _required(house, "ac_capacity_w", "house"),
        "ac_capacity_w",
    )

    # -----------------------------------------------------------------------
    # Default ceiling and sensor heights
    # -----------------------------------------------------------------------

    default_ceiling_height = feet_to_meters(
        _positive(
            _required(
                house,
                "default_ceiling_height_ft",
                "house",
            ),
            "default_ceiling_height_ft",
        )
    )

    default_sensor_height = feet_to_meters(
        _positive(
            _required(
                house,
                "default_sensor_height_ft",
                "house",
            ),
            "default_sensor_height_ft",
        )
    )

    # -----------------------------------------------------------------------
    # Rooms
    # -----------------------------------------------------------------------

    rooms_data = _get_table(
        house, "rooms", "house.rooms"
    )

    if not rooms_data:
        raise ConfigError(
            "At least one room must be defined."
        )

    valid_floors = {
        "basement",
        "ground",
        "second",
        "third",
    }

    valid_exposures = {
        "north",
        "south",
        "east",
        "west",
    }

    rooms: dict[str, RoomConfig] = {}

    for room_name, room_data in rooms_data.items():

        if not isinstance(room_data, dict):
            raise ConfigError(
                f"Room '{room_name}' must be a TOML table."
            )

        # Floor
        floor = _string(
            _required(room_data, "floor", room_name),
            f"{room_name}.floor",
        ).lower()

        if floor not in valid_floors:
            raise ConfigError(
                f"Room '{room_name}' has invalid floor '{floor}'. "
                f"Valid floors: {', '.join(sorted(valid_floors))}."
            )

        # Area
        area = square_feet_to_square_meters(
            _positive(
                _required(room_data, "area_ft2", room_name),
                f"{room_name}.area_ft2",
            )
        )

        # Ceiling height.
        # Use the house default when the room doesn't specify one.
        # Explicit heights may be above or below the default.
        ceiling_height_ft = room_data.get(
            "ceiling_height_ft",
            house["default_ceiling_height_ft"],
        )

        ceiling_height = feet_to_meters(
            _positive(
                ceiling_height_ft,
                f"{room_name}.ceiling_height_ft",
            )
        )

        # Exposure
        exposure_data = _required(
            room_data, "exposure", room_name
        )

        if not isinstance(exposure_data, list) or not exposure_data:
            raise ConfigError(
                f"Room '{room_name}' must have at least one "
                "exposure direction."
            )

        exposure = tuple(
            _string(
                direction,
                f"{room_name}.exposure entry",
            ).lower()
            for direction in exposure_data
        )

        invalid_exposure = set(exposure) - valid_exposures

        if invalid_exposure:
            raise ConfigError(
                f"Room '{room_name}' has invalid exposure "
                f"directions: {', '.join(sorted(invalid_exposure))}."
            )

        if len(exposure) != len(set(exposure)):
            raise ConfigError(
                f"Room '{room_name}' has duplicate exposure directions."
            )

        # -------------------------------------------------------------------
        # Room sensor
        # -------------------------------------------------------------------
        # A room has a sensor ONLY when its name appears in
        # thermostat.sensors.
        #
        # sensor_height_ft is optional. If omitted for an installed
        # sensor, default_sensor_height_ft is used.
        #
        # If the room is not in sensor_rooms, its sensor height is None,
        # regardless of whether sensor_height_ft is present in house.toml.

        sensor_height = None

        if room_name in sensor_rooms:

            height_ft = room_data.get(
                "sensor_height_ft",
                house["default_sensor_height_ft"],
            )

            height_ft = _positive(
                height_ft,
                f"{room_name}.sensor_height_ft",
            )

            sensor_height = feet_to_meters(height_ft)

            if sensor_height > ceiling_height:
                raise ConfigError(
                    f"Room '{room_name}' sensor height exceeds "
                    "the room ceiling height."
                )

        direct_roof = _boolean(
            room_data.get("direct_roof", False),
            f"{room_name}.direct_roof",
        )
        rooms[room_name] = RoomConfig(
            name=room_name,
            floor=floor,
            area_m2=area,
            ceiling_height_m=ceiling_height,
            exposure=exposure,
            sensor_height_m=sensor_height,
            direct_roof=direct_roof,
        )

    # -----------------------------------------------------------------------
    # Validate foundation / lowest configured floor
    # -----------------------------------------------------------------------

    configured_floors = {room.floor for room in rooms.values()}
    floor_order = {
        "basement": 0,
        "ground": 1,
        "second": 2,
        "third": 3,
    }
    lowest_floor = min(
        configured_floors,
        key=lambda floor: floor_order[floor],
    )

    if lowest_floor not in {"basement", "ground"}:
        raise ConfigError(
            "The lowest configured floor must be 'ground' or 'basement'."
        )

    # -----------------------------------------------------------------------
    # Validate thermostat sensor references
    # -----------------------------------------------------------------------

    for room_name in sensor_rooms:

        if room_name not in rooms:
            raise ConfigError(
                f"Thermostat sensor references unknown room "
                f"'{room_name}'."
            )

    # -----------------------------------------------------------------------
    # Thermostat physical location and built-in sensor
    # -----------------------------------------------------------------------

    location_data = _get_table(
        house,
        "thermostat_location",
        "house.thermostat_location",
    )

    location_room = _string(
        _required(
            location_data,
            "room",
            "house.thermostat_location",
        ),
        "thermostat_location.room",
    )

    if location_room not in rooms:
        raise ConfigError(
            f"Thermostat location references unknown room "
            f"'{location_room}'."
        )

    if "sensor_height_ft" in location_data:

        location_height = feet_to_meters(
            _positive(
                location_data["sensor_height_ft"],
                "thermostat_location.sensor_height_ft",
            )
        )

    else:
        location_height = default_sensor_height

    location_ceiling = rooms[location_room].ceiling_height_m

    if location_height > location_ceiling:
        raise ConfigError(
            "Thermostat sensor height exceeds the ceiling height "
            f"of room '{location_room}'."
        )

    thermostat_location = ThermostatLocationConfig(
        room=location_room,
        sensor_height_m=location_height,
    )

    # -----------------------------------------------------------------------
    # Total conditioned area and remainder area
    # -----------------------------------------------------------------------

    room_area = sum(
        room.area_m2 for room in rooms.values()
    )

    if "conditioned_area_ft2" in house:

        conditioned_area = square_feet_to_square_meters(
            _positive(
                house["conditioned_area_ft2"],
                "conditioned_area_ft2",
            )
        )

        if conditioned_area < room_area:
            difference = room_area - conditioned_area

            raise ConfigError(
                "Total room area exceeds conditioned area by "
                f"{difference:.2f} m². "
                "Increase conditioned_area_ft2 or correct room areas."
            )

    else:
        # If omitted, conditioned area is the sum of defined rooms.
        conditioned_area = room_area

    remainder_area = conditioned_area - room_area

    # Unassigned area remains in aggregate floor zones, never absorbed into
    # named rooms. Default allocation is proportional to explicitly defined
    # area on each configured floor; explicit ground/second values override it.
    configured_floor_areas = {
        floor: sum(room.area_m2 for room in rooms.values() if room.floor == floor)
        for floor in sorted({room.floor for room in rooms.values()}, key=lambda f: floor_order[f])
    }
    # A floor-specific override fixes that floor's unassigned area. Any
    # remaining unassigned area is distributed proportionally across floors
    # without an explicit override.
    floor_keys = {"ground": "unassigned_ground_area_ft2", "second": "unassigned_second_area_ft2", "third": "unassigned_third_area_ft2", "basement": "unassigned_basement_area_ft2"}
    remainder_by_floor = {}
    explicitly_assigned = 0.0
    for floor, key in floor_keys.items():
        if key in house:
            value = square_feet_to_square_meters(_nonnegative(house[key], f"house.{key}"))
            remainder_by_floor[floor] = value
            explicitly_assigned += value
    if explicitly_assigned > remainder_area + 1e-7:
        raise ConfigError("Explicit unassigned floor areas exceed the total unassigned conditioned area.")
    remaining_area = max(0.0, remainder_area - explicitly_assigned)
    unspecified_floors = [floor for floor in configured_floor_areas if floor not in remainder_by_floor]
    eligible_defined_area = sum(configured_floor_areas[floor] for floor in unspecified_floors)
    if remaining_area > 1e-9 and eligible_defined_area <= 0:
        raise ConfigError("Unassigned area remains but no unspecified configured floor is available to receive it.")
    for floor in unspecified_floors:
        remainder_by_floor[floor] = (remaining_area * configured_floor_areas[floor] / eligible_defined_area) if eligible_defined_area > 0 else 0.0

    internal_gains = _load_internal_gains(house, set(rooms))

    # Solar position and coarse surface-gain assumptions. Defaults keep older
    # house.toml files valid while allowing solar to be disabled explicitly.
    location = house.get("location", {})
    if not isinstance(location, dict):
        raise ConfigError("house.location must be a TOML table.")
    latitude = _number(location.get("latitude_deg", 30), "house.location.latitude_deg")
    longitude = _number(location.get("longitude_deg", -85), "house.location.longitude_deg")
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        raise ConfigError("Solar latitude/longitude are outside valid ranges.")
    timezone = _string(location.get("timezone", "America/Chicago"), "house.location.timezone")
    try:
        ZoneInfo(timezone)
    except ZoneInfoNotFoundError:
        raise ConfigError(f"Unknown IANA time zone '{timezone}'.") from None
    solar_data = house.get("solar", {})
    if not isinstance(solar_data, dict):
        raise ConfigError("house.solar must be a TOML table.")
    enabled = _boolean(solar_data.get("enabled", True), "house.solar.enabled")
    peak = _positive(solar_data.get("peak_irradiance_w_m2", 850.0), "house.solar.peak_irradiance_w_m2")
    absorptivity = _number(solar_data.get("absorptivity", 0.60), "house.solar.absorptivity")
    inward_fraction = _number(solar_data.get("inward_gain_fraction", 0.18), "house.solar.inward_gain_fraction")
    if not 0 <= absorptivity <= 1 or not 0 <= inward_fraction <= 1:
        raise ConfigError("Solar absorptivity and inward_gain_fraction must be between 0 and 1.")
    solar = SolarConfig(
        enabled, latitude, longitude, timezone, peak, absorptivity, inward_fraction,
        _positive(solar_data.get("thermal_time_constant_minutes", 120.0), "house.solar.thermal_time_constant_minutes"),
        _positive(solar_data.get("wall_r_value_si", 2.3), "house.solar.wall_r_value_si"),
        _positive(solar_data.get("roof_r_value_si", 4.4), "house.solar.roof_r_value_si"),
    )

    roof_data = house.get("roof", {})
    if not isinstance(roof_data, dict):
        raise ConfigError("house.roof must be a TOML table.")
    roof = RoofConfig(
        attic_rise_m=feet_to_meters(_positive(roof_data.get("attic_rise_ft", house["default_ceiling_height_ft"]), "house.roof.attic_rise_ft")),
        attic_roof_r_value_si=_positive(roof_data.get("attic_roof_r_value_si", solar.roof_r_value_si), "house.roof.attic_roof_r_value_si"),
        attic_ceiling_r_value_si=_positive(roof_data.get("attic_ceiling_r_value_si", 5.3), "house.roof.attic_ceiling_r_value_si"),
        direct_roof_r_value_si=_positive(roof_data.get("direct_roof_r_value_si", 3.5), "house.roof.direct_roof_r_value_si"),
    )

    return HouseConfig(
        furnace_capacity_w=furnace_capacity,
        # Existing simulation convention: cooling is negative.
        ac_capacity_w=-ac_capacity,
        conditioned_area_m2=conditioned_area,
        remainder_area_m2=remainder_area,
        remainder_area_by_floor_m2=remainder_by_floor,
        default_ceiling_height_m=default_ceiling_height,
        default_sensor_height_m=default_sensor_height,
        thermostat_location=thermostat_location,
        rooms=rooms,
        internal_gains=internal_gains,
        solar=solar,
        roof=roof,
    )


# ===========================================================================
# Environment configuration
# ===========================================================================

def _load_environment(environment_data: dict) -> EnvironmentConfig:
    section = _get_table(environment_data, "environment", "environment")
    duration_hours = _positive(
        _required(section, "duration_hours", "environment"),
        "environment.duration_hours",
    )

    forecast_data = _get_table(section, "forecast", "environment.forecast")
    current_interval = forecast_data.get("current_conditions_interval_minutes", 30)
    if isinstance(current_interval, bool) or current_interval not in (15, 30, 60):
        raise ConfigError("environment.forecast.current_conditions_interval_minutes must be 15, 30, or 60.")
    update_hours = forecast_data.get("forecast_update_interval_hours", 3)
    if isinstance(update_hours, bool) or not isinstance(update_hours, int) or not 1 <= update_hours <= 24:
        raise ConfigError("environment.forecast.forecast_update_interval_hours must be an integer from 1 to 24.")
    seed = forecast_data.get("random_seed", 240615)
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ConfigError("environment.forecast.random_seed must be an integer.")

    sensor_data = _get_table(section, "current_conditions_sensor", "environment.current_conditions_sensor")
    forecast = ForecastConfig(
        temperature_mean_offset_max_f=_nonnegative(forecast_data.get("temperature_mean_offset_max_f", 3.0), "environment.forecast.temperature_mean_offset_max_f"),
        temperature_magnitude_error_max_fraction=_nonnegative(forecast_data.get("temperature_magnitude_error_max_fraction", 0.15), "environment.forecast.temperature_magnitude_error_max_fraction"),
        temperature_peak_timing_error_max_hours=_nonnegative(forecast_data.get("temperature_peak_timing_error_max_hours", 1.5), "environment.forecast.temperature_peak_timing_error_max_hours"),
        solar_magnitude_error_max_fraction=_nonnegative(forecast_data.get("solar_magnitude_error_max_fraction", 0.25), "environment.forecast.solar_magnitude_error_max_fraction"),
        uncertainty_growth_max_fraction=_nonnegative(forecast_data.get("uncertainty_growth_max_fraction", 0.50), "environment.forecast.uncertainty_growth_max_fraction"),
        cloud_cover_error_max_fraction=_nonnegative(forecast_data.get("cloud_cover_error_max_fraction", 0.20), "environment.forecast.cloud_cover_error_max_fraction"),
        current_conditions_interval_minutes=current_interval,
        forecast_update_interval_hours=update_hours,
        random_seed=seed,
        temperature_bias_f=_number(sensor_data.get("temperature_bias_f", 0.0), "environment.current_conditions_sensor.temperature_bias_f"),
        temperature_noise_std_f=_nonnegative(sensor_data.get("temperature_noise_std_f", 0.15), "environment.current_conditions_sensor.temperature_noise_std_f"),
        solar_bias_fraction=_number(sensor_data.get("solar_bias_fraction", 0.0), "environment.current_conditions_sensor.solar_bias_fraction"),
        solar_noise_std_fraction=_nonnegative(sensor_data.get("solar_noise_std_fraction", 0.02), "environment.current_conditions_sensor.solar_noise_std_fraction"),
    )
    if forecast.temperature_magnitude_error_max_fraction > 1.0 or forecast.solar_magnitude_error_max_fraction > 1.0 or forecast.cloud_cover_error_max_fraction > 1.0:
        raise ConfigError("Forecast fractional error bounds cannot exceed 1.0.")

    scenarios_data = _get_table(section, "scenarios", "environment")
    scenarios: dict[str, EnvironmentScenarioConfig] = {}
    for name, raw in scenarios_data.items():
        if not isinstance(raw, dict):
            raise ConfigError(f"environment.scenarios.{name} must be a TOML table.")
        location = f"environment.scenarios.{name}"
        solar_factor = _number(_required(raw, "solar_weather_factor", location), f"{location}.solar_weather_factor")
        if not 0.0 <= solar_factor <= 1.0:
            raise ConfigError(f"{location}.solar_weather_factor must be between 0 and 1.")
        start_hour = _number(_required(raw, "solar_start_hour", location), f"{location}.solar_start_hour")
        end_hour = _number(_required(raw, "solar_end_hour", location), f"{location}.solar_end_hour")
        min_hour = _number(_required(raw, "minimum_temperature_hour", location), f"{location}.minimum_temperature_hour")
        max_hour = _number(_required(raw, "maximum_temperature_hour", location), f"{location}.maximum_temperature_hour")
        for label, value in (("solar_start_hour", start_hour), ("solar_end_hour", end_hour), ("minimum_temperature_hour", min_hour), ("maximum_temperature_hour", max_hour)):
            if not 0.0 <= value < 24.0:
                raise ConfigError(f"{location}.{label} must be between 0 and 24 hours.")
        if end_hour <= start_hour:
            raise ConfigError(f"{location}.solar_end_hour must be later than solar_start_hour.")
        minimum = _number(_required(raw, "minimum_temperature_f", location), f"{location}.minimum_temperature_f")
        maximum = _number(_required(raw, "maximum_temperature_f", location), f"{location}.maximum_temperature_f")
        if maximum <= minimum:
            raise ConfigError(f"{location}.maximum_temperature_f must exceed minimum_temperature_f.")
        if abs((max_hour - min_hour) % 24.0) < 1e-9:
            raise ConfigError(f"{location} minimum and maximum temperature hours cannot be identical.")
        scenarios[name] = EnvironmentScenarioConfig(
            date=_string(_required(raw, "date", location), f"{location}.date"),
            solar_weather_factor=solar_factor,
            minimum_temperature_f=minimum,
            minimum_temperature_hour=min_hour,
            maximum_temperature_f=maximum,
            maximum_temperature_hour=max_hour,
            solar_peak_w_m2=_nonnegative(_required(raw, "solar_peak_w_m2", location), f"{location}.solar_peak_w_m2"),
            solar_start_hour=start_hour,
            solar_end_hour=end_hour,
            start_temp_f=_number(_required(raw, "start_temp_f", location), f"{location}.start_temp_f"),
            title=_string(_required(raw, "title", location), f"{location}.title"),
            plot_filename=_string(_required(raw, "plot_filename", location), f"{location}.plot_filename"),
        )
    if not scenarios:
        raise ConfigError("environment.scenarios must contain at least one scenario.")
    return EnvironmentConfig(duration_hours=duration_hours, scenarios=scenarios, forecast=forecast)


# ===========================================================================
# Public configuration loader
# ===========================================================================

def load_config(
    config_path: str | Path | None = None,
    house_path: str | Path | None = None,
    thermostat_path: str | Path | None = None,
    environment_path: str | Path | None = None,
    project_root: str | Path | None = None,
) -> SimulationConfig:
    """
    Load, validate, and convert the simulation configuration.

    By default, config.toml, thermostat.toml, house.toml, and environment.toml
    are loaded from the project root.

    Relative paths are resolved from the project root.

    Returns:
        SimulationConfig: Unified configuration object using SI units.
    """

    # -----------------------------------------------------------------------
    # Determine project root
    # -----------------------------------------------------------------------

    if project_root is None:
        # config.py is located in <project_root>/src/config.py.
        root = Path(__file__).resolve().parents[1]

    else:
        root = Path(project_root).resolve()

    # -----------------------------------------------------------------------
    # Resolve configuration file paths
    # -----------------------------------------------------------------------

    config_path = _resolve_path(
        config_path or "config.toml",
        root,
    )

    house_path = _resolve_path(
        house_path or "house.toml",
        root,
    )
    thermostat_path = _resolve_path(
        thermostat_path or "thermostat.toml",
        root,
    )
    environment_path = _resolve_path(
        environment_path or "environment.toml",
        root,
    )

    # -----------------------------------------------------------------------
    # Load TOML files
    # -----------------------------------------------------------------------

    config_data = _load_toml(
        config_path,
        "config.toml",
    )

    house_data = _load_toml(
        house_path,
        "house.toml",
    )
    thermostat_data = _load_toml(
        thermostat_path,
        "thermostat.toml",
    )
    environment_data = _load_toml(
        environment_path,
        "environment.toml",
    )

    # -----------------------------------------------------------------------
    # Build configuration objects
    # -----------------------------------------------------------------------

    plotting = _load_plotting(
        config_data,
        root,
    )
    logging = _load_logging(config_data, root)
    archiving = _load_archiving(config_data)

    thermostat = _load_thermostat(
        thermostat_data,
    )
    measurements = _load_measurements(thermostat_data)

    house = _load_house(
        house_data,
        thermostat.sensors,
    )

    # -----------------------------------------------------------------------
    # Environment configuration
    # -----------------------------------------------------------------------

    environment = _load_environment(environment_data)

    # -----------------------------------------------------------------------
    # Return unified configuration
    # -----------------------------------------------------------------------

    return SimulationConfig(
        plotting=plotting,
        logging=logging,
        archiving=archiving,
        thermostat=thermostat,
        measurements=measurements,
        house=house,
        environment=environment,
        project_root=root,
    )