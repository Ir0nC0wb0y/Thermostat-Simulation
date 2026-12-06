"""Conventional single-setpoint cooling with configurable hysteresis."""

class CoolMode:
    def __init__(self, setpoint_f: float, switching_differential_f: float):
        self.setpoint_f = float(setpoint_f)
        self.switching_differential_f = float(switching_differential_f)
        self.relay_state = 0

    def process_control_loop(self, current_indoor_reading: float) -> int:
        temperature = float(current_indoor_reading)

        if self.relay_state == -1:
            # Once cooling, remain on until the setpoint is reached.
            if temperature <= self.setpoint_f:
                self.relay_state = 0
        elif temperature >= self.setpoint_f + self.switching_differential_f:
            self.relay_state = -1

        return self.relay_state
