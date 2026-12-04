# thermostat.py

class PredictiveThermostat:
    def __init__(self, target_setpoint=72.0):
        self.target = target_setpoint
        
        # --- HARDWARE RELAY STATE MACHINE CONSTRAINTS ---
        # Outputs: 0=Idle, 1=Heat, -1=Cool, 2=Fan Only
        self.current_relay_state = 0   
        self.last_mode_switch_time = -100
        self.min_run_time = 8          
        self.min_off_buffer = 20       
        self.mode_interlock = 90       
        self.last_type_change_time = -120
        self.last_active_track = 0     

        # --- MANDATORY FAN HOURLY ACCUMULATOR ---
        self.mandatory_fan_target = 15  # Minutes of required circulation per hour
        self.hourly_fan_accumulator = 0 # Tracks total fan run minutes this hour

        # --- DATA & OBSERVER LOGS ---
        self.indoor_history = []
        self.passive_velocity_dF_hr = 0.0
        
        self.primary_weight = 1.0
        self.peripheral_weights = {"south_bedroom": 0.6, "north_bedroom": 0.3}

    def process_control_loop(self, current_minute, zone_readings, forecast_12h):
        time_since_switch = current_minute - self.last_mode_switch_time
        time_since_type_change = current_minute - self.last_type_change_time

        # --- HOURLY FAN TICK RESET ---
        if current_minute > 0 and current_minute % 60 == 0:
            self.hourly_fan_accumulator = 0

        # =====================================================================
        # LAYER 1: DATA INGESTION (Asymmetric Fractional Weights)
        # =====================================================================
        weighted_sum = (zone_readings["core"] * self.primary_weight) + \
                       (zone_readings["south_bedroom"] * self.peripheral_weights["south_bedroom"]) + \
                       (zone_readings["north_bedroom"] * self.peripheral_weights["north_bedroom"])
        total_weight_scale = self.primary_weight + self.peripheral_weights["south_bedroom"] + self.peripheral_weights["north_bedroom"]
        current_indoor_reading = weighted_sum / total_weight_scale

        THERMAL_CAPACITY = 45000000.0
        FURNACE_IMPACT_PER_MIN = (17500.0 * 60.0) / THERMAL_CAPACITY
        AC_IMPACT_PER_MIN = (-10500.0 * 60.0) / THERMAL_CAPACITY

        # Accumulate run minutes for any state where the indoor blower fan is active
        if self.current_relay_state == 1:
            passive_sample = current_indoor_reading - (FURNACE_IMPACT_PER_MIN * min(time_since_switch, 1))
            self.hourly_fan_accumulator += 1 
        elif self.current_relay_state == -1:
            passive_sample = current_indoor_reading - (AC_IMPACT_PER_MIN * min(time_since_switch, 1))
            self.hourly_fan_accumulator += 1 
        elif self.current_relay_state == 2:
            passive_sample = current_indoor_reading
            self.hourly_fan_accumulator += 1 
        else:
            passive_sample = current_indoor_reading

        self.indoor_history.append(passive_sample)
        if len(self.indoor_history) > 45:
            self.indoor_history.pop(0)

        if len(self.indoor_history) >= 45:
            self.passive_velocity_dF_hr = ((self.indoor_history[-1] - self.indoor_history[0]) / 45.0) * 60.0
        else:
            self.passive_velocity_dF_hr = 0.0

        rate_per_hour = self.passive_velocity_dF_hr

        # =====================================================================
        # LAYER 2: SYSTEM INTENT ENGINE
        # =====================================================================
        dynamic_cool_target = max(self.target - 0.4, self.target - (rate_per_hour * 0.1))
        dynamic_heat_target = min(self.target + 0.4, self.target + (abs(rate_per_hour) * 0.1))

        system_intent = "INTENT_IDLE"

        if self.current_relay_state == 1: 
            if current_indoor_reading >= dynamic_heat_target: system_intent = "INTENT_IDLE"
            else: system_intent = "INTENT_HEAT"
        elif self.current_relay_state == -1: 
            if current_indoor_reading <= dynamic_cool_target: system_intent = "INTENT_IDLE"
            else: system_intent = "INTENT_COOL"
        elif self.current_relay_state == 2: 
            system_intent = "INTENT_IDLE" # Standalone fan drops if active thermal demands spike

        # --- REPAIRED COMPILER INTERCEPT ---
        if self.current_relay_state in [0, 2]:
            if current_indoor_reading > (self.target + 0.3) or (current_indoor_reading >= self.target and rate_per_hour > 0.4):
                system_intent = "INTENT_COOL"
            elif current_indoor_reading < (self.target - 0.3) or (current_indoor_reading <= self.target and rate_per_hour < -0.4):
                if len(forecast_12h) > 180 and forecast_12h[180] > (self.target + 1.5):
                    system_intent = "INTENT_IDLE"
                else:
                    system_intent = "INTENT_HEAT"

        # =====================================================================
        # LAYER 3: RELAY STATE MACHINE
        # =====================================================================
        if self.current_relay_state in [1, -1]:
            if time_since_switch < self.min_run_time:
                return self.current_relay_state, self.passive_velocity_dF_hr / 60.0, current_indoor_reading
            if system_intent == "INTENT_IDLE":
                self.current_relay_state = 0
                self.last_mode_switch_time = current_minute
            return self.current_relay_state, self.passive_velocity_dF_hr / 60.0, current_indoor_reading

        if self.current_relay_state == 2:
            if system_intent in ["INTENT_COOL", "INTENT_HEAT"]:
                self.current_relay_state = 0
                self.last_mode_switch_time = current_minute
                return 0, self.passive_velocity_dF_hr / 60.0, current_indoor_reading
                
            minute_of_hour = current_minute % 60
            minutes_remaining_in_hour = 60 - minute_of_hour
            needed_circulation_minutes = self.mandatory_fan_target - self.hourly_fan_accumulator
            
            if needed_circulation_minutes <= 0:
                self.current_relay_state = 0
                self.last_mode_switch_time = current_minute
            return self.current_relay_state, self.passive_velocity_dF_hr / 60.0, current_indoor_reading

        if self.current_relay_state == 0:
            if time_since_switch >= self.min_off_buffer:
                if system_intent == "INTENT_COOL":
                    if self.last_active_track == 1 and time_since_type_change < self.mode_interlock:
                        return 0, self.passive_velocity_dF_hr / 60.0, current_indoor_reading
                    if self.last_active_track != -1:
                        self.last_type_change_time = current_minute
                        self.last_active_track = -1
                    self.current_relay_state = -1
                    self.last_mode_switch_time = current_minute
                    return self.current_relay_state, self.passive_velocity_dF_hr / 60.0, current_indoor_reading

                elif system_intent == "INTENT_HEAT":
                    if self.last_active_track == -1 and time_since_type_change < self.mode_interlock:
                        return 0, self.passive_velocity_dF_hr / 60.0, current_indoor_reading
                    if self.last_active_track != 1:
                        self.last_type_change_time = current_minute
                        self.last_active_track = 1
                    self.current_relay_state = 1
                    self.last_mode_switch_time = current_minute
                    return self.current_relay_state, self.passive_velocity_dF_hr / 60.0, current_indoor_reading

            # Check hourly air mixing constraints
            minute_of_hour = current_minute % 60
            minutes_remaining_in_hour = 60 - minute_of_hour
            needed_circulation_minutes = self.mandatory_fan_target - self.hourly_fan_accumulator

            if needed_circulation_minutes >= minutes_remaining_in_hour and needed_circulation_minutes > 0:
                self.current_relay_state = 2 
                self.last_mode_switch_time = current_minute

        return self.current_relay_state, self.passive_velocity_dF_hr / 60.0, current_indoor_reading

