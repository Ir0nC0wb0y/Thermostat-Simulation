"""Off decision algorithm."""

from .thermostat_control import Decision, DecisionContext, EquipmentAction


class OffMode:
    def evaluate(self, context: DecisionContext) -> Decision:
        return Decision(EquipmentAction.OFF, "off_mode_selected")
