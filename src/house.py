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
NATURAL_INTERROOM_CONDUCTANCE_W_K = 8.0
FAN_INTERROOM_CONDUCTANCE_W_K = 30.0

# Generic combined roof-deck/attic-air thermal node.
ATTIC_EFFECTIVE_CAPACITY_J_M2_K = 45_000.0
SOLAR_EXTERIOR_FILM_RESISTANCE_M2_K_W = 0.04

FLOOR_ORDER = {
    "basement": 0,
    "ground": 1,
    "second": 2,
    "third": 3,
}

SYNTHETIC_ZONE_PREFIX = "__unmodeled_"
SYNTHETIC_GROUND_ZONE = "__unmodeled_ground__"
ATTIC_NODE_NAMES = ("attic_front", "attic_rear")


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

    def __init__(self, house_config, start_temp: float = 72.0, start_attic_temp: float | None = None):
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

        self.zone_temps = {name: self.start_temp_f for name in self.zone_areas_m2}
        self.slab_temp_f = self.start_temp_f
        attic_start = self.start_temp_f if start_attic_temp is None else float(start_attic_temp)
        if not math.isfinite(attic_start):
            raise ValueError("start_attic_temp must be finite.")
        self.start_attic_temp_f = attic_start
        self.attic_temps_f = {name: attic_start for name in ATTIC_NODE_NAMES}

        self.room_thermal_capacity_j_per_k = self._build_room_capacities()
        self.slab_area_m2 = self._calculate_slab_area()
        self.slab_capacity_j_per_k = (
            self.slab_area_m2 * SLAB_THICKNESS_M
            * CONCRETE_VOLUMETRIC_HEAT_CAPACITY_J_M3_K
        )

        self.attic_floor_area_m2, self.attic_rise_m, self.attic_roof_area_m2, self.attic_volume_m3 = self._calculate_attic_geometry()
        self.roof_area_m2 = self.attic_roof_area_m2 + sum(self.direct_roof_area_by_zone.values())
        self.attic_capacity_by_node_j_per_k = {}
        self.attic_roof_ua_by_node_w_per_k = {}
        self.attic_ceiling_ua_by_node_w_per_k = {}
        for name in ATTIC_NODE_NAMES:
            node_volume = self.attic_volume_m3 / 2.0
            node_roof_area = self.attic_roof_area_m2 / 2.0
            air_capacity = AIR_DENSITY_KG_M3 * AIR_SPECIFIC_HEAT_J_KG_K * node_volume
            roof_mass_capacity = node_roof_area * ATTIC_EFFECTIVE_CAPACITY_J_M2_K
            self.attic_capacity_by_node_j_per_k[name] = air_capacity + roof_mass_capacity
            self.attic_roof_ua_by_node_w_per_k[name] = node_roof_area / self.config.roof.attic_roof_r_value_si
            self.attic_ceiling_ua_by_node_w_per_k[name] = (self.attic_floor_area_m2 / 2.0) / self.config.roof.attic_ceiling_r_value_si
        self.attic_capacity_j_per_k = sum(self.attic_capacity_by_node_j_per_k.values())
        self.attic_outdoor_conductance_w_per_k = sum(self.attic_roof_ua_by_node_w_per_k.values())
        self.attic_ceiling_conductance_w_per_k = sum(self.attic_ceiling_ua_by_node_w_per_k.values())

        self.envelope_ua_by_zone = self._distribute_envelope_ua()
        self.direct_roof_ua_by_zone = {
            name: area / self.config.roof.direct_roof_r_value_si
            for name, area in self.direct_roof_area_by_zone.items()
        }
        self.air_exchange_ua_by_zone = self._distribute_air_exchange_ua()
        self.hvac_distribution = self._build_hvac_distribution()
        self.internal_gain_distribution = self._build_internal_gain_distribution()
        self.last_internal_gains_w = 0.0
        self.last_solar_gains_w = 0.0
        self.last_attic_solar_gain_w = 0.0
        self.last_attic_solar_by_node_w = {name: 0.0 for name in ATTIC_NODE_NAMES}
        self.last_attic_to_ceiling_w = 0.0
        self.last_attic_to_ceiling_by_node_w = {name: 0.0 for name in ATTIC_NODE_NAMES}
        self.last_wall_solar_by_zone = {name: 0.0 for name in self.zone_temps}
        self.last_direct_roof_solar_by_zone = {name: 0.0 for name in self.zone_temps}
        self.last_room_flux_by_zone = {name: 0.0 for name in self.zone_temps}
        self.last_heat_flows_w = {}
        self._solar_gain_state_by_zone = {name: 0.0 for name in self.zone_temps}
        self._direct_roof_solar_state_by_zone = {name: 0.0 for name in self.zone_temps}
        self._attic_solar_gain_state_w = 0.0
        self.slab_room_conductance_by_zone = self._build_slab_coupling()
        self.attic_room_conductance_by_node = self._build_attic_coupling()

        self.total_envelope_ua_w_per_k = (
            sum(self.envelope_ua_by_zone.values())
            + sum(self.direct_roof_ua_by_zone.values())
            + self.attic_outdoor_conductance_w_per_k
        )
        self.total_air_exchange_ua_w_per_k = sum(
            self.air_exchange_ua_by_zone.values()
        )
        self.total_room_thermal_capacity_j_per_k = sum(
            self.room_thermal_capacity_j_per_k.values()
        )
        self.total_thermal_capacity_j_per_k = (
            self.total_room_thermal_capacity_j_per_k
            + self.slab_capacity_j_per_k
            + self.attic_capacity_j_per_k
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

    @property
    def attic_temp_f(self) -> float:
        """Area/volume-averaged attic temperature retained for compatibility."""
        if not self.attic_temps_f:
            return self.start_temp_f
        return sum(self.attic_temps_f.values()) / len(self.attic_temps_f)

    @attic_temp_f.setter
    def attic_temp_f(self, value: float) -> None:
        for name in getattr(self, "attic_temps_f", {}):
            self.attic_temps_f[name] = float(value)

    def _build_zone_geometry(self) -> None:
        """Create named room zones plus one aggregate unmodeled zone per floor."""
        for name, room in self.config.rooms.items():
            self.zone_areas_m2[name] = room.area_m2
            self.zone_volumes_m3[name] = room.volume_m3
            self.zone_floors[name] = room.floor
            self.zone_exposure_counts[name] = len(room.exposure)

        for floor, area in self.config.remainder_area_by_floor_m2.items():
            if area <= 1e-12:
                continue
            name = f"{SYNTHETIC_ZONE_PREFIX}{floor}__"
            if name in self.zone_areas_m2:
                raise ValueError(f"Room name '{name}' is reserved.")
            self.zone_areas_m2[name] = area
            self.zone_volumes_m3[name] = area * self.config.default_ceiling_height_m
            self.zone_floors[name] = floor
            self.zone_exposure_counts[name] = 2

        if not self.zone_areas_m2:
            raise ValueError("House must contain at least one conditioned zone.")
        if not math.isclose(sum(self.zone_areas_m2.values()), self.config.conditioned_area_m2, rel_tol=1e-9, abs_tol=1e-8):
            raise ValueError("Modeled zone areas do not sum to conditioned floor area.")
        if not math.isclose(sum(self.zone_volumes_m3.values()), self.config.volume_m3, rel_tol=1e-9, abs_tol=1e-8):
            raise ValueError("Modeled zone volumes do not sum to configured house volume.")

        configured_floors = set(self.zone_floors.values())
        top_floor = max(configured_floors, key=lambda f: FLOOR_ORDER[f])
        self.direct_roof_area_by_zone = {}
        self.attic_ground_zone_areas = {}
        ground_area = sum(area for name, area in self.zone_areas_m2.items() if self.zone_floors[name] == "ground")
        second_area = sum(area for name, area in self.zone_areas_m2.items() if self.zone_floors[name] == "second")
        self.ground_floor_area_m2 = ground_area
        self.second_floor_area_m2 = second_area
        balanced_floors = ground_area > 0 and second_area > 0 and abs(ground_area-second_area) / max(ground_area, second_area) <= 0.10
        self.attic_geometry_mode = "standard" if balanced_floors else "wedge"
        attic_floor = "second" if balanced_floors else "ground"
        for name, area in self.zone_areas_m2.items():
            room = self.config.rooms.get(name)
            explicitly_direct = bool(room and room.direct_roof) or bool(room and room.ceiling_height_m > self.config.default_ceiling_height_m + 1e-9)
            if explicitly_direct or (self.zone_floors[name] == top_floor and not balanced_floors):
                self.direct_roof_area_by_zone[name] = area
            elif self.zone_floors[name] == attic_floor:
                self.attic_ground_zone_areas[name] = area

        self.extra_ground_area_m2 = max(0.0, ground_area - second_area)
        if balanced_floors:
            self.attic_plan_area_m2 = sum(self.attic_ground_zone_areas.values())
        else:
            explicit_direct_ground_area = sum(area for name, area in self.direct_roof_area_by_zone.items() if self.zone_floors[name] == "ground")
            self.attic_plan_area_m2 = max(0.0, self.extra_ground_area_m2 - explicit_direct_ground_area)
        eligible_area = sum(self.attic_ground_zone_areas.values())
        self.attic_ground_zone_shares = (
            {name: area / eligible_area for name, area in self.attic_ground_zone_areas.items()}
            if eligible_area > 0 else {}
        )
        self.direct_roof_zone_shares = {
            name: area / sum(self.direct_roof_area_by_zone.values())
            for name, area in self.direct_roof_area_by_zone.items()
        } if self.direct_roof_area_by_zone else {}
        self.top_floor_zone_shares = {
            name: share for name, share in self.direct_roof_zone_shares.items()
            if self.zone_floors[name] == top_floor
        }

    def _calculate_attic_geometry(self) -> tuple[float, float, float, float]:
        """Estimate a generic wedge attic over ground area beyond the second floor.

        Equivalent-square footprints avoid requiring a drawn floor plan.
        Similar floor areas (within 10%) use a conventional gable attic above
        the upper floor. Otherwise the attic is a wedge over the excess lower
        floor area.
        """
        plan_area = self.attic_plan_area_m2
        if plan_area <= 0.0 or self.ground_floor_area_m2 <= self.second_floor_area_m2:
            return 0.0, self.config.roof.attic_rise_m, 0.0, 0.0
        ground_side = math.sqrt(max(self.ground_floor_area_m2, 0.0))
        second_side = math.sqrt(max(self.second_floor_area_m2, 0.0))
        rise = self.config.roof.attic_rise_m
        if self.attic_geometry_mode == "standard":
            # Gable roof: two equal slopes spanning half the equivalent-square width.
            horizontal_run = max(second_side / 2.0, 1e-9)
            slope_factor = math.sqrt(1.0 + (rise / horizontal_run) ** 2)
        else:
            horizontal_run = max(ground_side - second_side, 1e-9)
            slope_factor = math.sqrt(1.0 + (rise / horizontal_run) ** 2)
        roof_area = plan_area * slope_factor
        volume = plan_area * rise / 2.0
        return plan_area, rise, roof_area, volume

    def _build_room_capacities(self) -> dict[str, float]:
        capacities = {}
        for name in self.zone_areas_m2:
            air_capacity = (
                AIR_DENSITY_KG_M3
                * AIR_SPECIFIC_HEAT_J_KG_K
                * self.zone_volumes_m3[name]
            )
            building_capacity = (
                BUILDING_HEAT_CAPACITY_J_M2_K
                * self.zone_areas_m2[name]
            )
            capacities[name] = air_capacity + building_capacity
        return capacities

    def _calculate_solar_gains(self, env_conditions: dict, dt_seconds: float) -> dict[str, float]:
        solar = self.config.solar
        zero = {name: 0.0 for name in self.zone_temps}
        if not solar.enabled:
            self._solar_gain_state_by_zone = zero.copy()
            self._direct_roof_solar_state_by_zone = zero.copy()
            self._attic_solar_gain_state_w = 0.0
            self.last_solar_gains_w = self.last_attic_solar_gain_w = 0.0
            self.last_attic_solar_by_node_w = {name: 0.0 for name in ATTIC_NODE_NAMES}
            self.last_wall_solar_by_zone = zero.copy()
            self.last_direct_roof_solar_by_zone = zero.copy()
            return zero

        minute = int(env_conditions.get("minute", 0))
        day_value = env_conditions.get("scenario_date", "2026-04-15")
        scenario_day = date.fromisoformat(day_value) if isinstance(day_value, str) else day_value
        if not isinstance(scenario_day, date):
            raise ValueError("scenario_date must be an ISO date or date object.")
        local_dt = datetime.combine(scenario_day, time()).replace(tzinfo=ZoneInfo(solar.timezone)) + timedelta(minutes=minute)
        elevation, azimuth = solar_position(local_dt, solar.latitude_deg, solar.longitude_deg)
        weather_factor = float(env_conditions.get("solar_weather_factor", 1.0))
        if not 0.0 <= weather_factor <= 1.0:
            raise ValueError("solar_weather_factor must be between 0 and 1.")
        peak = solar.peak_irradiance_w_m2 * weather_factor

        levels = max(1, len(set(self.zone_floors.values()) - {"basement"}))
        perimeter = 2.0 * (math.sqrt(max(self.config.conditioned_area_m2, 1e-9) * 1.5) + math.sqrt(max(self.config.conditioned_area_m2, 1e-9) / 1.5))
        wall_area = perimeter * (2.5 * levels)
        weights = {n: self.zone_areas_m2[n] * max(1, self.zone_exposure_counts[n]) for n in self.zone_temps}
        weight_total = sum(weights.values())
        wall_area_by_zone = {n: wall_area * w / weight_total for n, w in weights.items()}
        raw_wall = {}
        for name in self.zone_temps:
            room = self.config.rooms.get(name)
            exposures = room.exposure if room else ("north", "south", "east", "west")
            incident = sum(surface_irradiance_w_m2(elevation, azimuth, d, peak) for d in exposures) / max(1, len(exposures))
            absorbed = solar.absorptivity * incident * wall_area_by_zone[name]
            raw_wall[name] = absorbed * solar.inward_gain_fraction * 2.3 / solar.wall_r_value_si

        roof_irradiance = surface_irradiance_w_m2(elevation, azimuth, "roof", peak)
        absorbed_attic = solar.absorptivity * roof_irradiance * self.attic_roof_area_m2
        attic_solar_fraction = SOLAR_EXTERIOR_FILM_RESISTANCE_M2_K_W / (
            self.config.roof.attic_roof_r_value_si + SOLAR_EXTERIOR_FILM_RESISTANCE_M2_K_W
        )
        raw_attic = absorbed_attic * attic_solar_fraction
        raw_direct = {}
        for name, area in self.direct_roof_area_by_zone.items():
            absorbed = solar.absorptivity * roof_irradiance * area
            direct_solar_fraction = SOLAR_EXTERIOR_FILM_RESISTANCE_M2_K_W / (
                self.config.roof.direct_roof_r_value_si + SOLAR_EXTERIOR_FILM_RESISTANCE_M2_K_W
            )
            raw_direct[name] = absorbed * direct_solar_fraction

        alpha = 1.0 - math.exp(-dt_seconds / (solar.thermal_time_constant_minutes * 60.0))
        for name, target in raw_wall.items():
            self._solar_gain_state_by_zone[name] += alpha * (target - self._solar_gain_state_by_zone[name])
        for name in self.zone_temps:
            target = raw_direct.get(name, 0.0)
            self._direct_roof_solar_state_by_zone[name] += alpha * (target - self._direct_roof_solar_state_by_zone[name])
        self._attic_solar_gain_state_w += alpha * (raw_attic - self._attic_solar_gain_state_w)
        self.last_attic_solar_gain_w = self._attic_solar_gain_state_w
        self.last_attic_solar_by_node_w = {name: self.last_attic_solar_gain_w / 2.0 for name in ATTIC_NODE_NAMES}
        self.last_wall_solar_by_zone = self._solar_gain_state_by_zone.copy()
        self.last_direct_roof_solar_by_zone = self._direct_roof_solar_state_by_zone.copy()
        self.last_solar_gains_w = sum(self._solar_gain_state_by_zone.values()) + sum(self._direct_roof_solar_state_by_zone.values()) + self.last_attic_solar_gain_w
        return self._solar_gain_state_by_zone.copy()

    def _calculate_slab_area(self) -> float:
        slab_floor = "basement" if self.foundation_type == "basement" else "ground"
        return sum(
            area
            for name, area in self.zone_areas_m2.items()
            if self.zone_floors[name] == slab_floor
        )

    def _distribute_envelope_ua(self) -> dict[str, float]:
        """Allocate residual non-roof envelope UA among conditioned zones.

        Explicit roof assemblies are accounted for separately using their own
        R-values, so they are deducted from the legacy whole-envelope target.
        """
        target_total = ENVELOPE_UA_W_M2_K * self.config.conditioned_area_m2
        explicit_roof_ua = (
            sum(area / self.config.roof.direct_roof_r_value_si for area in self.direct_roof_area_by_zone.values())
            + self.attic_roof_area_m2 / self.config.roof.attic_roof_r_value_si
        )
        total_ua = max(0.0, target_total - explicit_roof_ua)
        weights = {}
        for name, area in self.zone_areas_m2.items():
            exposure_factor = 1.0 + 0.15 * max(self.zone_exposure_counts[name] - 1, 0)
            floor_factor = 0.65 if self.zone_floors[name] == "basement" else 1.0
            weights[name] = area * exposure_factor * floor_factor
        weight_total = sum(weights.values())
        return {name: total_ua * weight / weight_total for name, weight in weights.items()}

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
        total_area = sum(self.zone_areas_m2.values())
        return {
            name: area / total_area
            for name, area in self.zone_areas_m2.items()
        }

    def _build_slab_coupling(self) -> dict[str, float]:
        slab_floor = "basement" if self.foundation_type == "basement" else "ground"
        return {
            name: SLAB_ROOM_CONDUCTANCE_W_M2_K * area
            for name, area in self.zone_areas_m2.items()
            if self.zone_floors[name] == slab_floor
        }

    def _build_attic_coupling(self) -> dict[str, dict[str, float]]:
        """Connect each attic half to the conditioned ceiling area it represents."""
        result = {node: {} for node in ATTIC_NODE_NAMES}
        total_area = sum(self.attic_ground_zone_areas.values())
        if total_area <= 0.0:
            return result
        total_ceiling_ua = self.attic_floor_area_m2 / self.config.roof.attic_ceiling_r_value_si
        for node in ATTIC_NODE_NAMES:
            node_ua = total_ceiling_ua / 2.0
            result[node] = {
                name: node_ua * area / total_area
                for name, area in self.attic_ground_zone_areas.items()
            }
        return result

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

    def update_physics(
        self,
        env_conditions: dict,
        relay_state: int,
        dt_seconds: float = 60.0,
    ) -> dict[str, float]:
        """Advance the house thermal state by one time step."""
        if relay_state not in (-1, 0, 1, 2):
            raise ValueError("relay_state must be -1, 0, 1, or 2.")
        if not math.isfinite(float(dt_seconds)) or dt_seconds <= 0:
            raise ValueError("dt_seconds must be a finite positive number.")
        outdoor_f = float(env_conditions["outdoor_temp"])
        if not math.isfinite(outdoor_f):
            raise ValueError("outdoor_temp must be finite.")

        outdoor_c = _fahrenheit_to_celsius(outdoor_f)
        zone_temps_c = {name: _fahrenheit_to_celsius(temp) for name, temp in self.zone_temps.items()}
        slab_temp_c = _fahrenheit_to_celsius(self.slab_temp_f)
        attic_temps_c = {name: _fahrenheit_to_celsius(temp) for name, temp in self.attic_temps_f.items()}
        room_flux_w = {name: 0.0 for name in self.zone_temps}
        room_flows = {name: {
            "envelope": 0.0, "direct_roof": 0.0, "infiltration": 0.0,
            "interroom": 0.0, "slab": 0.0, "hvac": 0.0,
            "internal_gains": 0.0, "wall_solar": 0.0,
            "direct_roof_solar": 0.0, "attic_ceiling": 0.0,
        } for name in self.zone_temps}

        for name, temp_c in zone_temps_c.items():
            room_flows[name]["envelope"] = self.envelope_ua_by_zone[name] * (outdoor_c - temp_c)
            room_flows[name]["infiltration"] = self.air_exchange_ua_by_zone[name] * (outdoor_c - temp_c)
            room_flows[name]["direct_roof"] = self.direct_roof_ua_by_zone.get(name, 0.0) * (outdoor_c - temp_c)
            room_flux_w[name] += sum(room_flows[name][key] for key in ("envelope", "infiltration", "direct_roof"))

        interroom_conductance = FAN_INTERROOM_CONDUCTANCE_W_K if relay_state in (-1, 1, 2) else NATURAL_INTERROOM_CONDUCTANCE_W_K
        for room_a, room_b in combinations(self.zone_temps, 2):
            transfer_w = interroom_conductance * (zone_temps_c[room_b] - zone_temps_c[room_a])
            room_flux_w[room_a] += transfer_w
            room_flux_w[room_b] -= transfer_w
            room_flows[room_a]["interroom"] += transfer_w
            room_flows[room_b]["interroom"] -= transfer_w

        slab_flux_w = 0.0
        for name, conductance in self.slab_room_conductance_by_zone.items():
            transfer_w = conductance * (slab_temp_c - zone_temps_c[name])
            room_flux_w[name] += transfer_w
            room_flows[name]["slab"] += transfer_w
            slab_flux_w -= transfer_w

        hvac_watts = self.config.furnace_capacity_w if relay_state == 1 else self.config.ac_capacity_w if relay_state == -1 else 0.0
        for name, share in self.hvac_distribution.items():
            room_flows[name]["hvac"] = hvac_watts * share
            room_flux_w[name] += room_flows[name]["hvac"]

        minute = int(env_conditions.get("minute", 0))
        self.last_internal_gains_w, internal_by_zone = self._active_internal_gains(minute)
        for name, gain_w in internal_by_zone.items():
            room_flows[name]["internal_gains"] = gain_w
            room_flux_w[name] += gain_w

        solar_by_zone = self._calculate_solar_gains(env_conditions, dt_seconds)
        for name, gain_w in solar_by_zone.items():
            room_flows[name]["wall_solar"] = gain_w
            room_flux_w[name] += gain_w
        for name, gain_w in self.last_direct_roof_solar_by_zone.items():
            room_flows[name]["direct_roof_solar"] = gain_w
            room_flux_w[name] += gain_w

        attic_flux_by_node = {}
        attic_flows = {}
        self.last_attic_to_ceiling_by_node_w = {}
        for node in ATTIC_NODE_NAMES:
            outdoor_w = self.attic_roof_ua_by_node_w_per_k[node] * (outdoor_c - attic_temps_c[node])
            solar_w = self.last_attic_solar_by_node_w.get(node, 0.0)
            ceiling_w = 0.0
            for zone_name, conductance in self.attic_room_conductance_by_node[node].items():
                transfer_to_room = conductance * (attic_temps_c[node] - zone_temps_c[zone_name])
                room_flux_w[zone_name] += transfer_to_room
                room_flows[zone_name]["attic_ceiling"] += transfer_to_room
                ceiling_w -= transfer_to_room
            net = outdoor_w + solar_w + ceiling_w
            attic_flux_by_node[node] = net
            attic_flows[node] = {"solar": solar_w, "outdoor": outdoor_w, "ceiling": ceiling_w, "net": net}
            self.last_attic_to_ceiling_by_node_w[node] = -ceiling_w

        self.last_attic_to_ceiling_w = sum(self.last_attic_to_ceiling_by_node_w.values())
        self.last_attic_solar_gain_w = sum(self.last_attic_solar_by_node_w.values())
        self.last_heat_flows_w = {
            "rooms": {name: {**room_flows[name], "net": room_flux_w[name]} for name in self.zone_temps},
            "slab": {"room_exchange": slab_flux_w, "net": slab_flux_w},
            "attics": attic_flows,
            "attic": {
                "solar": sum(v["solar"] for v in attic_flows.values()),
                "outdoor": sum(v["outdoor"] for v in attic_flows.values()),
                "ceiling": sum(v["ceiling"] for v in attic_flows.values()),
                "net": sum(v["net"] for v in attic_flows.values()),
            },
        }

        new_zone_temps = {}
        for name, net_flux_w in room_flux_w.items():
            delta_c = net_flux_w * dt_seconds / self.room_thermal_capacity_j_per_k[name]
            new_zone_temps[name] = _celsius_to_fahrenheit(zone_temps_c[name] + delta_c)
        if self.slab_capacity_j_per_k > 0.0:
            self.slab_temp_f = _celsius_to_fahrenheit(slab_temp_c + slab_flux_w * dt_seconds / self.slab_capacity_j_per_k)
        for node, net_flux_w in attic_flux_by_node.items():
            capacity = self.attic_capacity_by_node_j_per_k[node]
            if capacity > 0.0:
                self.attic_temps_f[node] = _celsius_to_fahrenheit(attic_temps_c[node] + net_flux_w * dt_seconds / capacity)

        self.last_room_flux_by_zone = room_flux_w.copy()
        self.zone_temps = new_zone_temps
        return self.zone_temps

