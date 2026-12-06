# environments.py
import numpy as np

class FloridaShoulderEnvironment:
    """Scenario 1: Cold mornings (52°F), scorching afternoons (86°F), clear intense sun."""
    def __init__(self):
        self.total_minutes = 48 * 60
        self.time_axis = np.arange(0, self.total_minutes)
        self.outdoor_temps = 69.0 + 17.0 * np.sin(2 * np.pi * (self.time_axis - 600) / 1440)
        self.scenario_date = "2026-04-15"
        self.solar_weather_factor = 0.90
        self.solar_radiation = np.zeros(self.total_minutes)  # Legacy diagnostic input; house computes solar gains.

    def get_conditions(self, minute):
        return {"outdoor_temp": self.outdoor_temps[minute], "solar_load": self.solar_radiation[minute], "scenario_date": self.scenario_date, "solar_weather_factor": self.solar_weather_factor}
        
    def get_12h_forecast(self, current_minute):
        end_idx = min(current_minute + 720, self.total_minutes)
        return self.outdoor_temps[current_minute:end_idx]


class SummerBurnEnvironment:
    """Scenario 2: Hot nights (74°F) climbing to blistering afternoons (96°F), heavy radiation."""
    def __init__(self):
        self.total_minutes = 48 * 60
        self.time_axis = np.arange(0, self.total_minutes)
        self.outdoor_temps = 85.0 + 11.0 * np.sin(2 * np.pi * (self.time_axis - 600) / 1440)
        self.scenario_date = "2026-07-15"
        self.solar_weather_factor = 1.00
        self.solar_radiation = np.zeros(self.total_minutes)  # Legacy diagnostic input; house computes solar gains.

    def get_conditions(self, minute):
        return {"outdoor_temp": self.outdoor_temps[minute], "solar_load": self.solar_radiation[minute], "scenario_date": self.scenario_date, "solar_weather_factor": self.solar_weather_factor}
        
    def get_12h_forecast(self, current_minute):
        end_idx = min(current_minute + 720, self.total_minutes)
        return self.outdoor_temps[current_minute:end_idx]


class WinterDipEnvironment:
    """Scenario 3: Brisk daytime (55°F) crashing to a freezing overnight low (34°F), heavy overcast."""
    def __init__(self):
        self.total_minutes = 48 * 60
        self.time_axis = np.arange(0, self.total_minutes)
        self.outdoor_temps = 44.5 + 10.5 * np.sin(2 * np.pi * (self.time_axis - 400) / 1440)
        self.scenario_date = "2026-01-15"
        self.solar_weather_factor = 0.12
        self.solar_radiation = np.zeros(self.total_minutes) # Dense overcast scenario.

    def get_conditions(self, minute):
        return {"outdoor_temp": self.outdoor_temps[minute], "solar_load": self.solar_radiation[minute], "scenario_date": self.scenario_date, "solar_weather_factor": self.solar_weather_factor}
        
    def get_12h_forecast(self, current_minute):
        end_idx = min(current_minute + 720, self.total_minutes)
        return self.outdoor_temps[current_minute:end_idx]

