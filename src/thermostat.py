"""Thermostat mode selector, sensor wrapper, and equipment interface."""

from __future__ import annotations

from .thermostat_equipment import ThermostatEquipment
from .thermostat_measurements import TemperatureRateEstimator


class Thermostat:
    """Load a mode controller and apply common equipment constraints.

    Relay states: -1=cool, 0=idle, 1=heat, 2=fan-only.
    """

    def __init__(
        self,
        mode: str,
        sensor_weights: dict[str, float],
        switching_differential_f: float = 0.5,
        heat_setpoint_f: float | None = None,
        cool_setpoint_f: float | None = None,
        smart_setpoint_f: float | None = None,
        equipment_config=None,
        measurement_config=None,
    ):
        self.mode = mode.lower()
        self.measurements = TemperatureRateEstimator(
            passive_average_minutes=getattr(measurement_config, "passive_average_minutes", 45),
            heating_average_minutes=getattr(measurement_config, "heating_average_minutes", 60),
            heating_max_age_minutes=getattr(measurement_config, "heating_max_age_minutes", 180),
            cooling_average_minutes=getattr(measurement_config, "cooling_average_minutes", 60),
            cooling_max_age_minutes=getattr(measurement_config, "cooling_max_age_minutes", 180),
        )
        self.temperature_rates = self.measurements.rates
        self.sensor_weights = dict(sensor_weights)
        if not self.sensor_weights or any(weight <= 0 for weight in self.sensor_weights.values()):
            raise ValueError("At least one positive thermostat sensor weight is required.")

        self.equipment = ThermostatEquipment(
            min_active_time=getattr(equipment_config, "min_active_time", 0),
            min_inactive_time=getattr(equipment_config, "min_inactive_time", 0),
            min_fan_time_per_hour=getattr(equipment_config, "min_fan_time_per_hour", 0),
            min_fan_time=getattr(equipment_config, "min_fan_time", 0),
            min_heat_cool_changeover_time=getattr(
                equipment_config, "min_heat_cool_changeover_time", 0
            ),
            max_cycles_per_hour=getattr(equipment_config, "max_cycles_per_hour", 0),
            fan_on_delay=getattr(equipment_config, "fan_on_delay", 0),
            fan_off_delay=getattr(equipment_config, "fan_off_delay", 0),
        )

        if self.mode == "off":
            self.controller = None
        elif self.mode == "fan_only":
            from .thermostat_fan_only import FanOnlyMode
            self.controller = FanOnlyMode()
        elif self.mode == "heat":
            if heat_setpoint_f is None:
                raise ValueError("heat_setpoint_f is required for heat mode.")
            from .thermostat_heat import HeatMode
            self.controller = HeatMode(heat_setpoint_f, switching_differential_f)
        elif self.mode == "cool":
            if cool_setpoint_f is None:
                raise ValueError("cool_setpoint_f is required for cool mode.")
            from .thermostat_cool import CoolMode
            self.controller = CoolMode(cool_setpoint_f, switching_differential_f)
        elif self.mode == "auto":
            if heat_setpoint_f is None or cool_setpoint_f is None:
                raise ValueError("Both heat and cool setpoints are required for auto mode.")
            from .thermostat_auto import AutoMode
            self.controller = AutoMode(heat_setpoint_f, cool_setpoint_f, switching_differential_f)
        elif self.mode == "smart":
            if smart_setpoint_f is None:
                raise ValueError("smart_setpoint_f is required for smart mode.")
            from .thermostat_smart import PredictiveThermostat
            self.controller = PredictiveThermostat(target_setpoint=smart_setpoint_f, sensor_weights=self.sensor_weights)
        else:
            raise ValueError(f"Unsupported thermostat mode: {mode!r}")

        self.requested_state = 0
        self.actual_state = 0

    def _blend_sensors(self, zone_readings: dict[str, float]) -> float:
        missing = set(self.sensor_weights) - set(zone_readings)
        if missing:
            raise KeyError("Missing thermostat sensor readings: " + ", ".join(sorted(missing)))
        total_weight = sum(self.sensor_weights.values())
        return sum(zone_readings[name] * weight for name, weight in self.sensor_weights.items()) / total_weight

    def process_control_loop(self, current_minute: int, zone_readings: dict[str, float], forecast_12h):
        """Return (actual relay, trend °F/min, blended °F, requested relay)."""
        blended_temperature = self._blend_sensors(zone_readings)
        # The latest temperature change belongs to the relay state that was
        # active during the preceding interval (self.actual_state).
        self.temperature_rates = self.measurements.update(
            current_minute, blended_temperature, self.actual_state
        )
        passive_rate = self.temperature_rates.passive_f_per_hour
        passive_rate_per_minute = (passive_rate / 60.0) if passive_rate is not None else 0.0

        if self.mode == "off":
            requested = 0
        elif self.mode == "fan_only":
            requested = 2
        elif self.mode == "smart":
            requested, passive_rate, _ = self.controller.process_control_loop(
                current_minute, zone_readings, forecast_12h
            )
            passive_rate_per_minute = passive_rate
        else:
            requested = self.controller.process_control_loop(blended_temperature)

        self.requested_state = requested
        self.actual_state = self.equipment.apply(requested, current_minute, self.mode)

        # Auto's composed heat/cool controllers keep internal hysteresis state.
        # Reconcile that state to the equipment output after every decision so
        # a delayed or rejected request cannot leave a stale active latch.
        if self.mode == "auto":
            self.controller.sync_with_equipment(self.actual_state)

        return self.actual_state, passive_rate_per_minute, blended_temperature, requested
