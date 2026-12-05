# house.py

class House:
    def __init__(self, start_temp=72.0):
        self.zone_temps = {
            "core": start_temp,
            "south_bedroom": start_temp,
            "north_bedroom": start_temp
        }
        self.thermal_capacity = 45000000.0  
        self.insulation_r = 0.0020         
        self.internal_gain = 450.0        
        self.furnace_output = 20000.0     
        self.ac_output = -12500.0         

    def update_physics(self, env_conditions, relay_state):
        mass_ratios = {"core": 0.70, "south_bedroom": 0.15, "north_bedroom": 0.15}
        surface_ratios = {"core": 0.60, "south_bedroom": 0.20, "north_bedroom": 0.20}

        # --- DISTRIBUTE LOADS ---
        leakage_core = ((env_conditions["outdoor_temp"] - self.zone_temps["core"]) / self.insulation_r) * surface_ratios["core"]
        leakage_south = ((env_conditions["outdoor_temp"] - self.zone_temps["south_bedroom"]) / self.insulation_r) * surface_ratios["south_bedroom"]
        leakage_north = ((env_conditions["outdoor_temp"] - self.zone_temps["north_bedroom"]) / self.insulation_r) * surface_ratios["north_bedroom"]

        solar_core = env_conditions["solar_load"] * 0.50
        solar_south = env_conditions["solar_load"] * 0.40
        solar_north = env_conditions["solar_load"] * 0.10

        internal_core = self.internal_gain * 0.70
        internal_south = self.internal_gain * 0.15
        internal_north = self.internal_gain * 0.15

        # =====================================================================
        # DYNAMIC FLUID CONVECTION PARITY (The Fan Physics)
        # =====================================================================
        # If active heating/cooling is running OR if the mandatory circulation fan is on,
        # air resistance between doorways drops drastically, forcing rooms toward parity.
        if relay_state != 0: 
            R_inter = 0.002  # Low airflow resistance (High circulation mixing rate)
        else:
            R_inter = 0.015  # Stagnant air resistance (Natural slow convection)

        core_to_south_flux = (self.zone_temps["core"] - self.zone_temps["south_bedroom"]) / R_inter
        core_to_north_flux = (self.zone_temps["core"] - self.zone_temps["north_bedroom"]) / R_inter

        # Handle active equipment outputs
        # 1 = HEAT, -1 = COOL, 2 = FAN ONLY (Zero active compressor/furnace wattage)
        hvac_watts = self.furnace_output if relay_state == 1 else (self.ac_output if relay_state == -1 else 0.0)
        hvac_core = hvac_watts * mass_ratios["core"]
        hvac_south = hvac_watts * mass_ratios["south_bedroom"]
        hvac_north = hvac_watts * mass_ratios["north_bedroom"]

        # Calculate Net Flux
        flux_core = leakage_core + solar_core + internal_core - core_to_south_flux - core_to_north_flux + hvac_core
        flux_south = leakage_south + solar_south + internal_south + core_to_south_flux + hvac_south
        flux_north = leakage_north + solar_north + internal_north + core_to_north_flux + hvac_north

        # Integrate updates
        self.zone_temps["core"] += (flux_core * 60.0) / (self.thermal_capacity * mass_ratios["core"])
        self.zone_temps["south_bedroom"] += (flux_south * 60.0) / (self.thermal_capacity * mass_ratios["south_bedroom"])
        self.zone_temps["north_bedroom"] += (flux_north * 60.0) / (self.thermal_capacity * mass_ratios["north_bedroom"])

        return self.zone_temps

