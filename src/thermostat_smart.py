"""Predictive thermostat algorithm; equipment constraints live downstream."""


class PredictiveThermostat:
    def __init__(self, target_setpoint=72.0, sensor_weights=None):
        self.target = float(target_setpoint)
        self.sensor_weights = sensor_weights or {
            "core": 1.0,
            "south_bedroom": 0.6,
            "north_bedroom": 0.3,
        }
        self.previous_request = 0
        self.indoor_history = []
        self.passive_velocity_dF_hr = 0.0

    def process_control_loop(self, current_minute, zone_readings, forecast_12h):
        missing = set(self.sensor_weights) - set(zone_readings)
        if missing:
            raise KeyError("Missing thermostat sensor readings: " + ", ".join(sorted(missing)))
        total_weight = sum(self.sensor_weights.values())
        if total_weight <= 0:
            raise ValueError("At least one thermostat sensor weight must be positive.")
        current_indoor_reading = sum(
            zone_readings[name] * weight for name, weight in self.sensor_weights.items()
        ) / total_weight

        self.indoor_history.append(current_indoor_reading)
        if len(self.indoor_history) > 45:
            self.indoor_history.pop(0)
        if len(self.indoor_history) >= 45:
            self.passive_velocity_dF_hr = (
                (self.indoor_history[-1] - self.indoor_history[0]) / 44.0
            ) * 60.0
        else:
            self.passive_velocity_dF_hr = 0.0
        rate_per_hour = self.passive_velocity_dF_hr

        dynamic_cool_target = max(self.target - 0.4, self.target - (rate_per_hour * 0.1))
        dynamic_heat_target = min(self.target + 0.4, self.target + (abs(rate_per_hour) * 0.1))

        if self.previous_request == 1:
            intent = "INTENT_IDLE" if current_indoor_reading >= dynamic_heat_target else "INTENT_HEAT"
        elif self.previous_request == -1:
            intent = "INTENT_IDLE" if current_indoor_reading <= dynamic_cool_target else "INTENT_COOL"
        else:
            intent = "INTENT_IDLE"

        if self.previous_request in (0, 2):
            if current_indoor_reading > (self.target + 0.3) or (
                current_indoor_reading >= self.target and rate_per_hour > 0.4
            ):
                intent = "INTENT_COOL"
            elif current_indoor_reading < (self.target - 0.3) or (
                current_indoor_reading <= self.target and rate_per_hour < -0.4
            ):
                if len(forecast_12h) > 180 and forecast_12h[180] > (self.target + 1.5):
                    intent = "INTENT_IDLE"
                else:
                    intent = "INTENT_HEAT"

        requested = {
            "INTENT_COOL": -1,
            "INTENT_HEAT": 1,
            "INTENT_IDLE": 0,
        }[intent]
        self.previous_request = requested
        return requested, self.passive_velocity_dF_hr / 60.0, current_indoor_reading
