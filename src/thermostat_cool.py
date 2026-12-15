"""Conventional single-setpoint cooling with configurable hysteresis."""

from .thermostat_control import Decision, DecisionContext, EquipmentAction


class CoolMode:
    def __init__(self, setpoint_f: float, switching_differential_f: float):
        self.setpoint_f = float(setpoint_f)
        self.switching_differential_f = float(switching_differential_f)
        self.relay_state = 0

    def evaluate(self, context: DecisionContext) -> Decision:
        temperature = context.measurements.combined_temp
        requested = self.process_control_loop(temperature)
        reason = (
            "cooling_demand" if requested == -1
            else "cooling_satisfied" if temperature <= self.setpoint_f
            else "within_cooling_deadband"
        )
        return Decision(EquipmentAction(requested), reason)

    def process_control_loop(self, current_indoor_reading: float) -> int:
        """Legacy-compatible decision method retained for existing callers/tests."""
        temperature = float(current_indoor_reading)
        if self.relay_state == -1:
            if temperature <= self.setpoint_f:
                self.relay_state = 0
        elif temperature >= self.setpoint_f + self.switching_differential_f:
            self.relay_state = -1
        return self.relay_state
