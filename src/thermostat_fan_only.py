"""Fan-only decision algorithm."""

from .thermostat_control import Decision, DecisionContext, EquipmentAction


class FanOnlyMode:
    def evaluate(self, context: DecisionContext) -> Decision:
        return Decision(EquipmentAction.FAN_ONLY, "fan_only_mode_selected")

    def process_control_loop(self, current_indoor_reading: float) -> int:
        return int(EquipmentAction.FAN_ONLY)
