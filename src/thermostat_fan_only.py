"""Thermostat mode that runs the blower continuously without temperature control."""

class FanOnlyMode:
    def process_control_loop(self, current_indoor_reading: float) -> int:
        return 2
