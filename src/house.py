"""Simplified residential thermal model for thermostat simulation.

Temperatures exposed by this class are in degrees Fahrenheit to remain
compatible with the existing thermostat and environment modules. Thermal
calculations use SI units internally (W, J/K, and degrees Celsius).

The model intentionally uses aggregate, tunable assumptions rather than
attempting to reproduce an individual building assembly.
"""

from __future__ import annotations

from itertools import combinations
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo
import math

from .solar import solar_position, surface_irradiance_w_m2


# ---------------------------------------------------------------------------
# Initial generic residential assumptions
# ---------------------------------------------------------------------------

# Effective building mass participating in room temperature changes.
BUILDING_HEAT_CAPACITY_J_M2_K = 100_000.0

# Air properties near ordinary residential indoor conditions.
AIR_DENSITY_KG_M3 = 1.20
AIR_SPECIFIC_HEAT_J_KG_K = 1_005.0

# Aggregate conductive envelope heat loss, normalized by conditioned floor
# area. Infiltration is calculated separately and is not included here.
ENVELOPE_UA_W_M2_K = 1.50

# Constant whole-house infiltration assumption.
INFILTRATION_ACH = 0.35

# One simplified concrete slab node. 100 mm concrete at approximately
# 2.0 MJ/(m³ K) gives 200 kJ/(m² K).
SLAB_THICKNESS_M = 0.10
CONCRETE_VOLUMETRIC_HEAT_CAPACITY_J_M3_K = 2_000_000.0
SLAB_ROOM_CONDUCTANCE_W_M2_K = 5.0

# Simplified inter-room heat exchange. The fan increases mixing, but the
# model does not attempt to calculate duct/register airflow.
NATURAL_INTERROOM_CONDUCTANCE_W_K = 0.35

# Coupling between room air and the effective room/building thermal mass.
ROOM_AIR_MASS_CONDUCTANCE_W_M2_K = 3.0

# Generic roof/attic node assumptions. The node represents the roof deck and
# attic air as one effective thermal mass; it is deliberately not an attic
# ventilation or detailed roof-assembly model.
ATTIC_EFFECTIVE_CAPACITY_J_M2_K = 45_000.0
ATTIC_OUTDOOR_CONDUCTANCE_W_M2_K = 12.0

# Generic central forced-air circulation: approximately 400 CFM per nominal
# ton of cooling. This is a whole-house airflow assumption, not a duct design.
AIRFLOW_CFM_PER_TON = 400.0
WATTS_PER_TON = 3516.85

FLOOR_ORDER = {
    "basement": 0,
    "ground": 1,
    "second": 2,
    "third": 3,
}

SYNTHETIC_GROUND_ZONE = "__unmodeled_ground__"


def _fahrenheit_to_celsius(value: float) -> float:
    return (value - 32.0) * 5.0 / 9.0


def _celsius_to_fahrenheit(value: float) -> float:
    return value * 9.0 / 5.0 + 32.0


class House:
    """A multi-zone, single-node-per-room residential thermal model.

    Args:
        house_config: HouseConfig returned by ``src.config.load_config``.
        start_temp: Initial room and slab temperature in degrees Fahrenheit.

    Relay states:
        -1: cooling
         0: idle
         1: heating
         2: fan only
    """

    def __init__(self, house_config, start_temp: float = 72.0):
        if not math.isfinite(float(start_temp)):
            raise ValueError("start_temp must be finite.")

        self.config = house_config
        self.start_temp_f = float(start_temp)
        self.foundation_type = self._infer_foundation_type()

        self.zone_areas_m2: dict[str, float] = {}
        self.zone_volumes_m3: dict[str, float] = {}
        self.zone_floors: dict[str, str] = {}
        self.zone_exposure_counts: dict[str, int] = {}

        self._build_zone_geometry()

        # The room air and effective building mass are separate thermal nodes.
        # zone_temps remains the public air-temperature mapping for compatibility
        # with thermostat, plotting, and diagnostic code.
        self.zone_temps = {name: self.start_temp_f for name in self.zone_areas_m2}
        self.zone_mass_temps = {name: self.start_temp_f for name in self.zone_areas_m2}
        self.slab_temp_f = self.start_temp_f
        self.attic_temp_f = self.start_temp_f

        self.room_air_capacity_j_per_k = self._build_room_air_capacities()
        self.room_mass_capacity_j_per_k = self._build_room_mass_capacities()
        # Backward-compatible aggregate capacity diagnostic.
        self.room_thermal_capacity_j_per_k = {
            name: self.room_air_capacity_j_per_k[name] + self.room_mass_capacity_j_per_k[name]
            for name in self.zone_areas_m2
        }
        self.slab_area_m2 = self._calculate_slab_area()
        self.slab_capacity_j_per_k = (
            self.slab_area_m2
            * SLAB_THICKNESS_M
            * CONCRETE_VOLUMETRIC_HEAT_CAPACITY_J_M3_K
        )
        self.roof_area_m2 = self._calculate_roof_area()
        self.attic_capacity_j_per_k = (
            self.roof_area_m2 * ATTIC_EFFECTIVE_CAPACITY_J_M2_K
        )
        self.attic_outdoor_conductance_w_per_k = (
            self.roof_area_m2 * ATTIC_OUTDOOR_CONDUCTANCE_W_M2_K
        )
        self.attic_ceiling_conductance_w_per_k = (
            self.roof_area_m2 / self.config.solar.roof_r_value_si
        )
        self.top_floor_zone_shares = self._build_top_floor_zone_shares()

        self.envelope_ua_by_zone = self._distribute_envelope_ua()
        self.air_exchange_ua_by_zone = self._distribute_air_exchange_ua()
        self.hvac_distribution = self._build_hvac_distribution()
        self.internal_gain_distribution = self._build_internal_gain_distribution()
        self.last_internal_gains_w = 0.0
        self.last_solar_gains_w = 0.0
        self._solar_gain_state_by_zone = {name: 0.0 for name in self.zone_temps}
        self._attic_solar_gain_state_w = 0.0
        self.last_attic_solar_gain_w = 0.0
        self.last_attic_to_ceiling_w = 0.0
        self.slab_room_conductance_by_zone = self._build_slab_coupling()

        self.total_envelope_ua_w_per_k = sum(
            self.envelope_ua_by_zone.values()
        )
        self.total_air_exchange_ua_w_per_k = sum(
            self.air_exchange_ua_by_zone.values()
        )
        self.total_room_air_capacity_j_per_k = sum(self.room_air_capacity_j_per_k.values())
        self.total_room_mass_capacity_j_per_k = sum(self.room_mass_capacity_j_per_k.values())
        self.total_room_thermal_capacity_j_per_k = (
            self.total_room_air_capacity_j_per_k + self.total_room_mass_capacity_j_per_k
        )
        self.total_thermal_capacity_j_per_k = (
            self.total_room_thermal_capacity_j_per_k
            + self.slab_capacity_j_per_k
        )

    def _infer_foundation_type(self) -> str:
        floors = {room.floor for room in self.config.rooms.values()}
        if not floors:
            raise ValueError("At least one configured room is required.")

        lowest = min(floors, key=lambda floor: FLOOR_ORDER[floor])
        if lowest == "basement":
            return "basement"
        if lowest == "ground":
            return "slab_on_grade"

        raise ValueError(
            "The lowest configured floor must be 'ground' or 'basement'."
        )

    def _build_zone_geometry(self) -> None:
        """Build configured rooms plus one aggregate zone for unassigned area.

        Unassigned conditioned area remains an explicit generic ground-floor
        zone. It is not silently added to configured rooms, which would distort
        their geometry, solar exposure, thermal mass, and HVAC allocation.
        """
        rooms = self.config.rooms
        remainder = self.config.remainder_area_m2

        for name, room in rooms.items():
            self.zone_areas_m2[name] = room.area_m2
            self.zone_volumes_m3[name] = room.volume_m3
            self.zone_floors[name] = room.floor
            self.zone_exposure_counts[name] = len(room.exposure)

        if remainder > 0.0:
            if SYNTHETIC_GROUND_ZONE in self.zone_areas_m2:
                raise ValueError(f"Room name '{SYNTHETIC_GROUND_ZONE}' is reserved.")
            self.zone_areas_m2[SYNTHETIC_GROUND_ZONE] = remainder
            self.zone_volumes_m3[SYNTHETIC_GROUND_ZONE] = (
                remainder * self.config.default_ceiling_height_m
            )
            self.zone_floors[SYNTHETIC_GROUND_ZONE] = "ground"
            self.zone_exposure_counts[SYNTHETIC_GROUND_ZONE] = 4

        configured_volume = sum(self.zone_volumes_m3.values())
        if not math.isclose(configured_volume, self.config.volume_m3, rel_tol=1e-9, abs_tol=1e-8):
            raise ValueError(
                "Internal zone-volume allocation does not match configured "
                f"house volume ({configured_volume} != {self.config.volume_m3})."
            )
        configured_area = sum(self.zone_areas_m2.values())
        if not math.isclose(configured_area, self.config.conditioned_area_m2, rel_tol=1e-9, abs_tol=1e-8):
            raise ValueError(
                "Internal zone-area allocation does not match configured "
                f"conditioned area ({configured_area} != {self.config.conditioned_area_m2})."
            )

    def _build_room_air_capacities(self) -> dict[str, float]:
        return {
            name: AIR_DENSITY_KG_M3 * AIR_SPECIFIC_HEAT_J_KG_K * self.zone_volumes_m3[name]
            for name in self.zone_areas_m2
        }

    def _build_room_mass_capacities(self) -> dict[str, float]:
        return {
            name: BUILDING_HEAT_CAPACITY_J_M2_K * self.zone_areas_m2[name]
            for name in self.zone_areas_m2
        }

    def _calculate_roof_area(self) -> float:
        floor_names = set(self.zone_floors.values())
        above_grade_levels = max(1, len(floor_names - {"basement"}))
        return self.config.conditioned_area_m2 / above_grade_levels

    def _build_top_floor_zone_shares(self) -> dict[str, float]:
        top_floor = max(set(self.zone_floors.values()), key=lambda f: FLOOR_ORDER[f])
        top_zones = {
            name: self.zone_areas_m2[name]
            for name in self.zone_areas_m2
            if self.zone_floors[name] == top_floor
        }
        total = sum(top_zones.values())
        return {name: area / total for name, area in top_zones.items()}

    def _calculate_slab_area(self) -> float:
        slab_floor = "basement" if self.foundation_type == "basement" else "ground"
        return sum(
            area
            for name, area in self.zone_areas_m2.items()
            if self.zone_floors[name] == slab_floor
        )

    def _distribute_envelope_ua(self) -> dict[str, float]:
        """Allocate a whole-house conductive UA among modeled zones.

        The total is fixed by conditioned area. Exposure count and basement
        location affect relative allocation, not the whole-house total.
        """

        total_ua = (
            ENVELOPE_UA_W_M2_K * self.config.conditioned_area_m2
        )
        weights = {}
        for name, area in self.zone_areas_m2.items():
            exposure_factor = 1.0 + 0.15 * max(
                self.zone_exposure_counts[name] - 1, 0
            )
            floor_factor = 0.65 if self.zone_floors[name] == "basement" else 1.0
            weights[name] = area * exposure_factor * floor_factor

        weight_total = sum(weights.values())
        return {
            name: total_ua * weight / weight_total
            for name, weight in weights.items()
        }

    def _distribute_air_exchange_ua(self) -> dict[str, float]:
        total_volume = self.config.volume_m3
        volume_flow_m3_s = (
            INFILTRATION_ACH * total_volume / 3600.0
        )
        total_ua = (
            AIR_DENSITY_KG_M3
            * AIR_SPECIFIC_HEAT_J_KG_K
            * volume_flow_m3_s
        )
        return {
            name: total_ua * volume / total_volume
            for name, volume in self.zone_volumes_m3.items()
        }

    def _build_hvac_distribution(self) -> dict[str, float]:
        """Allocate central supply airflow/capacity by zone air volume."""
        total_volume = sum(self.zone_volumes_m3.values())
        return {
            name: volume / total_volume
            for name, volume in self.zone_volumes_m3.items()
        }

    @property
    def return_air_temperature_f(self) -> float:
        """Volume-weighted aggregate return-air temperature from all zones."""
        total_volume = sum(self.zone_volumes_m3.values())
        return sum(
            self.zone_temps[name] * self.zone_volumes_m3[name]
            for name in self.zone_temps
        ) / total_volume

    def _central_airflow_m3_s(self) -> float:
        nominal_tons = abs(self.config.ac_capacity_w) / WATTS_PER_TON
        airflow_cfm = max(0.0, nominal_tons * AIRFLOW_CFM_PER_TON)
        return airflow_cfm * 0.00047194745

    def _build_slab_coupling(self) -> dict[str, float]:
        slab_floor = "basement" if self.foundation_type == "basement" else "ground"
        return {
            name: SLAB_ROOM_CONDUCTANCE_W_M2_K * area
            for name, area in self.zone_areas_m2.items()
            if self.zone_floors[name] == slab_floor
        }

    def _build_internal_gain_distribution(self) -> dict[str, float]:
        """Distribute unassigned internal gains by effective zone floor area."""
        total_area = sum(self.zone_areas_m2.values())
        return {name: area / total_area for name, area in self.zone_areas_m2.items()}

    def _active_internal_gains(self, minute: int) -> tuple[float, dict[str, float]]:
        config = self.config.internal_gains
        by_zone = {name: 0.0 for name in self.zone_temps}
        if not config.enabled:
            return 0.0, by_zone

        for name, share in self.internal_gain_distribution.items():
            by_zone[name] += config.background_load_w * share

        hour = (minute % 1440) / 60.0
        for schedule in config.schedules:
            active = (
                schedule.start_hour <= hour < schedule.end_hour
                if schedule.start_hour < schedule.end_hour
                else hour >= schedule.start_hour or hour < schedule.end_hour
            )
            if not active:
                continue
            if schedule.room is None:
                for name, share in self.internal_gain_distribution.items():
                    by_zone[name] += schedule.sensible_gain_w * share
            else:
                by_zone[schedule.room] += schedule.sensible_gain_w

        return sum(by_zone.values()), by_zone

    def _calculate_solar_gains(self, env_conditions: dict, dt_seconds: float) -> dict[str, float]:
        """Calculate wall solar gains and absorbed solar energy at the roof node.

        Roof irradiation heats the shared attic/roof thermal node. Only wall
        irradiation is assigned directly to individual zone mass nodes.
        """
        solar = self.config.solar
        zero = {name: 0.0 for name in self.zone_temps}
        if not solar.enabled:
            self._solar_gain_state_by_zone = zero.copy()
            self._attic_solar_gain_state_w = 0.0
            self.last_solar_gains_w = 0.0
            self.last_attic_solar_gain_w = 0.0
            return zero

        minute = int(env_conditions.get("minute", 0))
        day_value = env_conditions.get("scenario_date", "2026-04-15")
        if isinstance(day_value, str):
            scenario_day = date.fromisoformat(day_value)
        elif isinstance(day_value, date):
            scenario_day = day_value
        else:
            raise ValueError("scenario_date must be an ISO date or date object.")
        local_dt = datetime.combine(scenario_day, time()).replace(tzinfo=ZoneInfo(solar.timezone))
        local_dt += timedelta(minutes=minute)
        elevation, azimuth = solar_position(local_dt, solar.latitude_deg, solar.longitude_deg)
        weather_factor = float(env_conditions.get("solar_weather_factor", 1.0))
        if not 0.0 <= weather_factor <= 1.0:
            raise ValueError("solar_weather_factor must be between 0 and 1.")
        effective_peak = solar.peak_irradiance_w_m2 * weather_factor

        floor_names = set(self.zone_floors.values())
        above_grade_levels = max(1, len(floor_names - {"basement"}))
        footprint = self.roof_area_m2
        perimeter = 2.0 * (math.sqrt(footprint * 1.5) + math.sqrt(footprint / 1.5))
        above_grade_height = 2.5 * above_grade_levels
        total_wall_area = perimeter * above_grade_height
        room_weights = {
            name: self.zone_areas_m2[name] * max(1, self.zone_exposure_counts[name])
            for name in self.zone_temps
        }
        total_weight = sum(room_weights.values())
        wall_area_by_zone = {
            name: total_wall_area * weight / total_weight
            for name, weight in room_weights.items()
        }

        raw_wall_gains = zero.copy()
        for name in self.zone_temps:
            room = self.config.rooms.get(name)
            exposures = room.exposure if room else ("north", "south", "east", "west")
            incident_wall = sum(
                surface_irradiance_w_m2(elevation, azimuth, direction, effective_peak)
                for direction in exposures
            ) / max(1, len(exposures))
            absorbed_wall_w = solar.absorptivity * incident_wall * wall_area_by_zone[name]
            wall_inward_fraction = solar.inward_gain_fraction * 2.3 / solar.wall_r_value_si
            raw_wall_gains[name] = absorbed_wall_w * wall_inward_fraction

        roof_irradiance = surface_irradiance_w_m2(
            elevation, azimuth, "roof", effective_peak
        )
        raw_attic_gain_w = solar.absorptivity * roof_irradiance * self.roof_area_m2

        alpha = 1.0 - math.exp(
            -dt_seconds / (solar.thermal_time_constant_minutes * 60.0)
        )
        for name, target_w in raw_wall_gains.items():
            self._solar_gain_state_by_zone[name] += alpha * (
                target_w - self._solar_gain_state_by_zone[name]
            )
        self._attic_solar_gain_state_w += alpha * (
            raw_attic_gain_w - self._attic_solar_gain_state_w
        )
        self.last_attic_solar_gain_w = self._attic_solar_gain_state_w
        self.last_solar_gains_w = (
            sum(self._solar_gain_state_by_zone.values())
            + self.last_attic_solar_gain_w
        )
        return self._solar_gain_state_by_zone.copy()

    def update_physics(
        self,
        env_conditions: dict,
        relay_state: int,
        dt_seconds: float = 60.0,
    ) -> dict[str, float]:
        """Advance the two-node-per-zone house model by one time step.

        Zone air temperatures are the public ``zone_temps`` values. Effective
        building mass has an independent, slower temperature state. The
        central blower exchanges air through a shared return/supply stream;
        it does not directly condition the building-mass nodes.
        """
        if relay_state not in (-1, 0, 1, 2):
            raise ValueError("relay_state must be -1, 0, 1, or 2.")
        if not math.isfinite(float(dt_seconds)) or dt_seconds <= 0:
            raise ValueError("dt_seconds must be a finite positive number.")

        outdoor_f = float(env_conditions["outdoor_temp"])
        if not math.isfinite(outdoor_f):
            raise ValueError("outdoor_temp must be finite.")
        outdoor_c = _fahrenheit_to_celsius(outdoor_f)
        air_c = {n: _fahrenheit_to_celsius(t) for n, t in self.zone_temps.items()}
        mass_c = {n: _fahrenheit_to_celsius(t) for n, t in self.zone_mass_temps.items()}
        slab_c = _fahrenheit_to_celsius(self.slab_temp_f)
        attic_c = _fahrenheit_to_celsius(self.attic_temp_f)

        air_flux = {n: 0.0 for n in self.zone_temps}
        mass_flux = {n: 0.0 for n in self.zone_temps}

        # Exterior envelope and infiltration act on different physical nodes:
        # conductive envelope exchange acts on building mass; fresh-air exchange
        # acts directly on room air.
        for name in self.zone_temps:
            mass_flux[name] += self.envelope_ua_by_zone[name] * (outdoor_c - mass_c[name])
            air_flux[name] += self.air_exchange_ua_by_zone[name] * (outdoor_c - air_c[name])

            coupling = ROOM_AIR_MASS_CONDUCTANCE_W_M2_K * self.zone_areas_m2[name]
            transfer = coupling * (mass_c[name] - air_c[name])
            air_flux[name] += transfer
            mass_flux[name] -= transfer

        # Weak passive mixing between zones when the blower is off.
        for room_a, room_b in combinations(self.zone_temps, 2):
            transfer = NATURAL_INTERROOM_CONDUCTANCE_W_K * (air_c[room_b] - air_c[room_a])
            air_flux[room_a] += transfer
            air_flux[room_b] -= transfer

        # Shared central return/supply model. Return temperature is the
        # volume-weighted blend; supply temperature reflects the equipment's
        # actual delivered capacity at the assumed whole-house airflow.
        if relay_state in (-1, 1, 2):
            return_temp_c = sum(air_c[n] * self.hvac_distribution[n] for n in air_c)
            total_flow = self._central_airflow_m3_s()
            if relay_state == 1:
                hvac_watts = self.config.furnace_capacity_w
            elif relay_state == -1:
                hvac_watts = self.config.ac_capacity_w
            else:
                hvac_watts = 0.0
            heat_capacity_rate = AIR_DENSITY_KG_M3 * AIR_SPECIFIC_HEAT_J_KG_K * total_flow
            supply_temp_c = return_temp_c
            if heat_capacity_rate > 0.0:
                supply_temp_c += hvac_watts / heat_capacity_rate
            for name, share in self.hvac_distribution.items():
                zone_flow = total_flow * share
                air_flux[name] += (
                    AIR_DENSITY_KG_M3 * AIR_SPECIFIC_HEAT_J_KG_K
                    * zone_flow * (supply_temp_c - air_c[name])
                )

        # Calculate this step's wall and roof solar inputs before assembling
        # the corresponding thermal-node energy balances.
        solar_by_zone = self._calculate_solar_gains(env_conditions, dt_seconds)

        # Roof/attic node exchanges heat with outdoors and the top-floor
        # ceiling/building mass. Roof solar is absorbed here, not assigned to
        # upstairs rooms. Roof R-value controls the inward ceiling transfer.
        attic_flux = self.last_attic_solar_gain_w
        attic_flux += self.attic_outdoor_conductance_w_per_k * (outdoor_c - attic_c)
        attic_to_ceiling = self.attic_ceiling_conductance_w_per_k * (attic_c - sum(
            mass_c[name] * share for name, share in self.top_floor_zone_shares.items()
        ))
        attic_flux -= attic_to_ceiling
        self.last_attic_to_ceiling_w = attic_to_ceiling
        for name, share in self.top_floor_zone_shares.items():
            mass_flux[name] += attic_to_ceiling * share

        # Slab exchanges heat with the building-mass node, not directly with
        # the room air. This avoids treating the slab as an air-conditioning load.
        slab_flux = 0.0
        for name, conductance in self.slab_room_conductance_by_zone.items():
            transfer = conductance * (slab_c - mass_c[name])
            mass_flux[name] += transfer
            slab_flux -= transfer

        # Wall solar gains enter the effective building mass. Roof solar has
        # already entered the attic node above; it is not double-counted here.
        for name, gain_w in solar_by_zone.items():
            mass_flux[name] += gain_w

        # Internal sensible gains are applied to room air (the fast response).
        minute = int(env_conditions.get("minute", 0))
        self.last_internal_gains_w, internal_by_zone = self._active_internal_gains(minute)
        for name, gain_w in internal_by_zone.items():
            air_flux[name] += gain_w

        # Explicit Euler integration using beginning-of-step fluxes.
        new_air = {}
        new_mass = {}
        for name in self.zone_temps:
            air_delta = air_flux[name] * dt_seconds / self.room_air_capacity_j_per_k[name]
            mass_delta = mass_flux[name] * dt_seconds / self.room_mass_capacity_j_per_k[name]
            new_air[name] = _celsius_to_fahrenheit(air_c[name] + air_delta)
            new_mass[name] = _celsius_to_fahrenheit(mass_c[name] + mass_delta)

        if self.slab_capacity_j_per_k > 0.0:
            self.slab_temp_f = _celsius_to_fahrenheit(
                slab_c + slab_flux * dt_seconds / self.slab_capacity_j_per_k
            )
        if self.attic_capacity_j_per_k > 0.0:
            self.attic_temp_f = _celsius_to_fahrenheit(
                attic_c + attic_flux * dt_seconds / self.attic_capacity_j_per_k
            )
        self.zone_temps = new_air
        self.zone_mass_temps = new_mass
        return self.zone_temps
