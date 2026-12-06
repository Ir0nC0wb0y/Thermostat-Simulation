"""Dual-setpoint thermostat composed from the heat and cool modes."""

from .thermostat_heat import HeatMode
from .thermostat_cool import CoolMode


class AutoMode:
    def __init__(
        self,
        heat_setpoint_f: float,
        cool_setpoint_f: float,
        switching_differential_f: float,
    ):
        # Reuse the single-mode controllers rather than duplicating their logic.
        self.heat = HeatMode(heat_setpoint_f, switching_differential_f)
        self.cool = CoolMode(cool_setpoint_f, switching_differential_f)

    def process_control_loop(self, current_indoor_reading: float) -> int:
        # The configured deadband (cool setpoint > heat setpoint) prevents
        # simultaneous calls. The active controller owns its own hysteresis.
        if self.heat.relay_state == 1:
            return self.heat.process_control_loop(current_indoor_reading)
        if self.cool.relay_state == -1:
            return self.cool.process_control_loop(current_indoor_reading)

        heat_state = self.heat.process_control_loop(current_indoor_reading)
        if heat_state == 1:
            return heat_state
        return self.cool.process_control_loop(current_indoor_reading)

    def sync_with_equipment(self, actual_state: int) -> None:
        """Align internal hysteresis latches with the equipment's actual state."""
        self.heat.relay_state = 1 if actual_state == 1 else 0
        self.cool.relay_state = -1 if actual_state == -1 else 0
