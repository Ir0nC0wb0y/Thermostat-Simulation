"""Thermostat mode selector and common sensor-ingestion wrapper."""

from __future__ import annotations


class Thermostat:
    """Load one thermostat mode and expose a common control-loop interface.

    Relay states: -1=cool, 0=idle/off, 1=heat, 2=fan-only.
    Setpoints and switching differential are supplied in degrees Fahrenheit.
    """

    def __init__(
        self,
        mode: str,
        sensor_weights: dict[str, float],
        switching_differential_f: float = 0.5,
        heat_setpoint_f: float | None = None,
        cool_setpoint_f: float | None = None,
        smart_setpoint_f: float | None = None,
    ):
        self.mode = mode.lower()
        self.sensor_weights = dict(sensor_weights)
        if not self.sensor_weights or any(weight <= 0 for weight in self.sensor_weights.values()):
            raise ValueError("At least one positive thermostat sensor weight is required.")

        if self.mode == "off":
            # Off is the absence of an active controller.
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
            self.controller = AutoMode(
                heat_setpoint_f, cool_setpoint_f, switching_differential_f
            )
        elif self.mode == "smart":
            if smart_setpoint_f is None:
                raise ValueError("smart_setpoint_f is required for smart mode.")
            from .thermostat_smart import PredictiveThermostat
            self.controller = PredictiveThermostat(
                target_setpoint=smart_setpoint_f,
                sensor_weights=self.sensor_weights,
            )
        else:
            raise ValueError(f"Unsupported thermostat mode: {mode!r}")

    def _blend_sensors(self, zone_readings: dict[str, float]) -> float:
        missing = set(self.sensor_weights) - set(zone_readings)
        if missing:
            raise KeyError(
                "Missing thermostat sensor readings: "
                + ", ".join(sorted(missing))
            )
        total_weight = sum(self.sensor_weights.values())
        return sum(
            zone_readings[name] * weight
            for name, weight in self.sensor_weights.items()
        ) / total_weight

    def process_control_loop(
        self, current_minute: int, zone_readings: dict[str, float], forecast_12h
    ) -> tuple[int, float, float]:
        """Return (relay state, passive rate °F/min, blended temperature °F)."""

        blended_temperature = self._blend_sensors(zone_readings)

        if self.mode == "smart":
            return self.controller.process_control_loop(
                current_minute, zone_readings, forecast_12h
            )

        if self.mode == "off":
            return 0, 0.0, blended_temperature

        relay_state = self.controller.process_control_loop(blended_temperature)
        return relay_state, 0.0, blended_temperature
