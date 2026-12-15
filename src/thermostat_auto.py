"""Dual-setpoint thermostat composed from the heat and cool algorithms."""

from .thermostat_heat import HeatMode
from .thermostat_cool import CoolMode
from .thermostat_control import Decision, DecisionContext, EquipmentAction


class AutoMode:
    def __init__(self, heat_setpoint_f: float, cool_setpoint_f: float, switching_differential_f: float):
        self.heat = HeatMode(heat_setpoint_f, switching_differential_f)
        self.cool = CoolMode(cool_setpoint_f, switching_differential_f)

    def evaluate(self, context: DecisionContext) -> Decision:
        requested = self.process_control_loop(context.measurements.combined_temp)
        reason = (
            "heating_demand" if requested == 1
            else "cooling_demand" if requested == -1
            else "within_auto_deadband"
        )
        return Decision(EquipmentAction(requested), reason)

    def process_control_loop(self, current_indoor_reading: float) -> int:
        if self.heat.relay_state == 1:
            return self.heat.process_control_loop(current_indoor_reading)
        if self.cool.relay_state == -1:
            return self.cool.process_control_loop(current_indoor_reading)
        heat_state = self.heat.process_control_loop(current_indoor_reading)
        if heat_state == 1:
            return heat_state
        return self.cool.process_control_loop(current_indoor_reading)

    def sync_with_equipment(self, actual_state: int) -> None:
        self.heat.relay_state = 1 if actual_state == 1 else 0
        self.cool.relay_state = -1 if actual_state == -1 else 0
