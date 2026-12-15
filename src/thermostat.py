"""Physical thermostat: mode selection, decision orchestration, and safety boundary."""

from __future__ import annotations

import math

from .thermostat_control import (
    Decision,
    DecisionContext,
    EquipmentAction,
    Measurements,
)
from .thermostat_equipment import ThermostatEquipment
from .thermostat_measurements import TemperatureRateEstimator


class ThermostatSafetyStop(RuntimeError):
    """Raised after the thermostat has issued a latched equipment ESTOP."""


class Thermostat:
    """Represent the physical thermostat surrounding selectable algorithms.

    Relay states: -1=cool, 0=off/idle, 1=heat, 2=fan-only.
    Decision algorithms receive a context snapshot and never receive the
    equipment manager itself.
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
        if not self.sensor_weights or any(
            isinstance(weight, bool) or not isinstance(weight, (int, float))
            or not math.isfinite(weight) or weight <= 0
            for weight in self.sensor_weights.values()
        ):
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

        # Import locally to keep the shared contracts independent of mode code.
        from .thermostat_off import OffMode
        from .thermostat_fan_only import FanOnlyMode
        from .thermostat_heat import HeatMode
        from .thermostat_cool import CoolMode
        from .thermostat_auto import AutoMode

        # Instances are retained for the thermostat's lifetime. This is
        # important for controller-owned hysteresis and future Smart state.
        self.controllers = {
            "off": OffMode(),
            "fan_only": FanOnlyMode(),
        }
        if heat_setpoint_f is not None:
            self.controllers["heat"] = HeatMode(heat_setpoint_f, switching_differential_f)
        if cool_setpoint_f is not None:
            self.controllers["cool"] = CoolMode(cool_setpoint_f, switching_differential_f)
        if heat_setpoint_f is not None and cool_setpoint_f is not None:
            self.controllers["auto"] = AutoMode(
                heat_setpoint_f, cool_setpoint_f, switching_differential_f
            )

        # Smart remains on its existing implementation until the final Smart
        # refactor. It is intentionally not folded into the new context API yet.
        self.smart_controller = None
        if smart_setpoint_f is not None:
            from .thermostat_smart import PredictiveThermostat
            self.smart_controller = PredictiveThermostat(
                target_setpoint=smart_setpoint_f,
                sensor_weights=self.sensor_weights,
            )

        if self.mode not in ("off", "fan_only", "heat", "cool", "auto", "smart"):
            raise ValueError(f"Unsupported thermostat mode: {mode!r}")
        if self.mode not in self.controllers and self.mode != "smart":
            required = {
                "heat": "heat_setpoint_f",
                "cool": "cool_setpoint_f",
                "auto": "both heat_setpoint_f and cool_setpoint_f",
            }[self.mode]
            raise ValueError(f"{required} is required for {self.mode} mode.")
        if self.mode == "smart" and self.smart_controller is None:
            raise ValueError("smart_setpoint_f is required for smart mode.")

        self.controller = self.smart_controller if self.mode == "smart" else self.controllers[self.mode]
        self.requested_state = int(EquipmentAction.OFF)
        self.actual_state = int(EquipmentAction.OFF)
        self.last_decision = Decision(EquipmentAction.OFF, "thermostat_initialized")
        self.last_context: DecisionContext | None = None

    def _blend_sensors(self, zone_readings: dict[str, float]) -> float:
        missing = set(self.sensor_weights) - set(zone_readings)
        if missing:
            raise KeyError("Missing thermostat sensor readings: " + ", ".join(sorted(missing)))
        total_weight = sum(self.sensor_weights.values())
        values = []
        for name, weight in self.sensor_weights.items():
            value = zone_readings[name]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"Invalid thermostat sensor reading for {name!r}.")
            values.append(value * weight)
        blended = sum(values) / total_weight
        if not math.isfinite(blended):
            raise ValueError("Blended thermostat temperature is not finite.")
        return blended

    def _estop(self, reason: str, current_minute: int) -> None:
        self.equipment.estop(reason, current_minute)
        self.actual_state = int(EquipmentAction.OFF)
        self.requested_state = int(EquipmentAction.OFF)
        raise ThermostatSafetyStop(
            f"Thermostat ESTOP at simulation minute {current_minute}: {reason}"
        )

    def process_control_loop(self, current_minute: int, zone_readings: dict[str, float] | None, forecast_12h, measurements_snapshot: Measurements | None = None, current_conditions=None):
        """Evaluate the selected algorithm and return the legacy simulation tuple.

        Return: (actual relay, passive trend °F/min, blended °F, requested relay).
        The tuple is retained temporarily so the existing simulation/reporting
        pipeline can be refactored independently from the controller interface.
        """
        if self.equipment.estop_latched:
            raise ThermostatSafetyStop(
                f"Thermostat is latched in ESTOP: {self.equipment.estop_reason}"
            )

        try:
            if measurements_snapshot is None:
                blended_temperature = self._blend_sensors(zone_readings or {})
            else:
                blended_temperature = measurements_snapshot.combined_temp
            if blended_temperature is None or not math.isfinite(blended_temperature):
                self._estop("Critical blended indoor temperature unavailable", current_minute)
        except ThermostatSafetyStop:
            raise
        except Exception as exc:
            self._estop(
                f"Critical measurement unavailable: {type(exc).__name__}: {exc}",
                current_minute,
            )

        # The latest temperature change belongs to the relay state active
        # during the preceding interval.
        try:
            if measurements_snapshot is None:
                self.temperature_rates = self.measurements.update(
                    current_minute, blended_temperature, self.actual_state
                )
            else:
                from .thermostat_measurements import TemperatureRates
                self.temperature_rates = TemperatureRates(
                    passive_f_per_hour=measurements_snapshot.rate_passive,
                    heating_f_per_hour=measurements_snapshot.rate_active_heat,
                    cooling_f_per_hour=measurements_snapshot.rate_active_cool,
                )
        except Exception as exc:
            self._estop(
                f"Critical measurement processing failure ({type(exc).__name__}): {exc}",
                current_minute,
            )
        rates = self.temperature_rates
        passive_rate_per_minute = (
            rates.passive_f_per_hour / 60.0
            if rates.passive_f_per_hour is not None else 0.0
        )

        try:
            equipment_status = self.equipment.get_status(current_minute)
            context = DecisionContext(
                equipment=equipment_status,
                measurements=measurements_snapshot or Measurements(
                    combined_temp=blended_temperature,
                    rate_passive=rates.passive_f_per_hour,
                    rate_active_cool=rates.cooling_f_per_hour,
                    rate_active_heat=rates.heating_f_per_hour,
                ),
                current_conditions=current_conditions,
                forecast=forecast_12h,
            )
            self.last_context = context

            if self.mode == "smart":
                # Transitional compatibility bridge. Smart's decision logic is
                # deliberately deferred; it will adopt evaluate(context) later.
                requested, passive_rate_per_minute, _ = self.smart_controller.process_control_loop(
                    current_minute, zone_readings, forecast_12h
                )
                decision = Decision(
                    EquipmentAction(requested),
                    "legacy_smart_controller",
                )
            else:
                decision = self.controller.evaluate(context)

            if not isinstance(decision, Decision):
                raise TypeError("Decision controller must return a Decision instance.")
            requested = int(decision.requested_action)
            self.last_decision = decision
            self.requested_state = requested
            self.actual_state = self.equipment.apply(requested, current_minute)

            if self.mode == "auto":
                self.controller.sync_with_equipment(self.actual_state)

        except ThermostatSafetyStop:
            raise
        except Exception as exc:
            self._estop(
                f"Decision algorithm failure ({type(exc).__name__}): {exc}",
                current_minute,
            )

        return (
            self.actual_state,
            passive_rate_per_minute,
            blended_temperature,
            self.requested_state,
        )
