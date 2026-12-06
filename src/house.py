"""Simplified residential thermal model for thermostat simulation.

Temperatures exposed by this class are in degrees Fahrenheit to remain
compatible with the existing thermostat and environment modules. Thermal
calculations use SI units internally (W, J/K, and degrees Celsius).

The model intentionally uses aggregate, tunable assumptions rather than
attempting to reproduce an individual building assembly.
"""

from __future__ import annotations

from itertools import combinations
import math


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

        self.zone_temps = {
            name: self.start_temp_f for name in self.zone_areas_m2
        }
        self.slab_temp_f = self.start_temp_f

        self.room_thermal_capacity_j_per_k = self._build_room_capacities()
        self.slab_area_m2 = self._calculate_slab_area()
        self.slab_capacity_j_per_k = (
            self.slab_area_m2
            * SLAB_THICKNESS_M
            * CONCRETE_VOLUMETRIC_HEAT_CAPACITY_J_M3_K
        )

        self.envelope_ua_by_zone = self._distribute_envelope_ua()
        self.air_exchange_ua_by_zone = self._distribute_air_exchange_ua()
        self.hvac_distribution = self._build_hvac_distribution()
        self.internal_gain_distribution = self._build_internal_gain_distribution()
        self.last_internal_gains_w = 0.0
        self.slab_room_conductance_by_zone = self._build_slab_coupling()

        self.total_envelope_ua_w_per_k = sum(
            self.envelope_ua_by_zone.values()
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
        """Build effective room geometry and allocate remainder area to ground.

        Unassigned conditioned area is never assigned to basement rooms.
        It is distributed among explicitly configured ground-floor rooms by
        area. If no ground-floor room exists, a synthetic aggregate ground
        zone represents that area.
        """

        rooms = self.config.rooms
        remainder = self.config.remainder_area_m2
        ground_rooms = [
            room for room in rooms.values() if room.floor == "ground"
        ]

        for name, room in rooms.items():
            self.zone_areas_m2[name] = room.area_m2
            self.zone_volumes_m3[name] = room.volume_m3
            self.zone_floors[name] = room.floor
            self.zone_exposure_counts[name] = len(room.exposure)

        if remainder > 0.0:
            if ground_rooms:
                ground_area = sum(room.area_m2 for room in ground_rooms)
                for room in ground_rooms:
                    share = remainder * room.area_m2 / ground_area
                    self.zone_areas_m2[room.name] += share
                    self.zone_volumes_m3[room.name] += (
                        share * self.config.default_ceiling_height_m
                    )
            else:
                if SYNTHETIC_GROUND_ZONE in self.zone_areas_m2:
                    raise ValueError(
                        f"Room name '{SYNTHETIC_GROUND_ZONE}' is reserved."
                    )
                self.zone_areas_m2[SYNTHETIC_GROUND_ZONE] = remainder
                self.zone_volumes_m3[SYNTHETIC_GROUND_ZONE] = (
                    remainder * self.config.default_ceiling_height_m
                )
                self.zone_floors[SYNTHETIC_GROUND_ZONE] = "ground"
                self.zone_exposure_counts[SYNTHETIC_GROUND_ZONE] = 1

        configured_volume = sum(self.zone_volumes_m3.values())
        if not math.isclose(
            configured_volume, self.config.volume_m3, rel_tol=1e-9, abs_tol=1e-8
        ):
            raise ValueError(
                "Internal zone-volume allocation does not match configured "
                f"house volume ({configured_volume} != {self.config.volume_m3})."
            )

        configured_area = sum(self.zone_areas_m2.values())
        if not math.isclose(
            configured_area,
            self.config.conditioned_area_m2,
            rel_tol=1e-9,
            abs_tol=1e-8,
        ):
            raise ValueError(
                "Internal zone-area allocation does not match configured "
                f"conditioned area ({configured_area} != "
                f"{self.config.conditioned_area_m2})."
            )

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
        """Advance the house thermal state by one time step.

        ``env_conditions['outdoor_temp']`` is in degrees Fahrenheit.
        Internal sensible gains use env_conditions["minute"] as the
        simulation clock; omitted minute defaults to zero for direct tests.
        """

        if relay_state not in (-1, 0, 1, 2):
            raise ValueError("relay_state must be -1, 0, 1, or 2.")
        if not math.isfinite(float(dt_seconds)) or dt_seconds <= 0:
            raise ValueError("dt_seconds must be a finite positive number.")

        outdoor_f = float(env_conditions["outdoor_temp"])
        if not math.isfinite(outdoor_f):
            raise ValueError("outdoor_temp must be finite.")

        outdoor_c = _fahrenheit_to_celsius(outdoor_f)
        zone_temps_c = {
            name: _fahrenheit_to_celsius(temp)
            for name, temp in self.zone_temps.items()
        }
        slab_temp_c = _fahrenheit_to_celsius(self.slab_temp_f)

        room_flux_w = {name: 0.0 for name in self.zone_temps}

        # Conductive envelope loss and infiltration heat exchange.
        for name, room_temp_c in zone_temps_c.items():
            delta_to_outdoor = outdoor_c - room_temp_c
            room_flux_w[name] += (
                self.envelope_ua_by_zone[name] * delta_to_outdoor
            )
            room_flux_w[name] += (
                self.air_exchange_ua_by_zone[name] * delta_to_outdoor
            )

        # Inter-room heat exchange. The central blower increases mixing.
        interroom_conductance = (
            FAN_INTERROOM_CONDUCTANCE_W_K
            if relay_state in (-1, 1, 2)
            else NATURAL_INTERROOM_CONDUCTANCE_W_K
        )
        for room_a, room_b in combinations(self.zone_temps, 2):
            transfer_w = interroom_conductance * (
                zone_temps_c[room_b] - zone_temps_c[room_a]
            )
            room_flux_w[room_a] += transfer_w
            room_flux_w[room_b] -= transfer_w

        # Room/slab heat exchange. The slab has its own thermal capacity.
        slab_flux_w = 0.0
        for name, conductance in self.slab_room_conductance_by_zone.items():
            transfer_to_room_w = conductance * (
                slab_temp_c - zone_temps_c[name]
            )
            room_flux_w[name] += transfer_to_room_w
            slab_flux_w -= transfer_to_room_w

        # Central forced-air HVAC capacity is distributed by effective zone
        # floor area. Cooling capacity is negative in HouseConfig.
        if relay_state == 1:
            hvac_watts = self.config.furnace_capacity_w
        elif relay_state == -1:
            hvac_watts = self.config.ac_capacity_w
        else:
            hvac_watts = 0.0

        for name, share in self.hvac_distribution.items():
            room_flux_w[name] += hvac_watts * share

        # Generic internal sensible heat gains. Unassigned loads are
        # distributed by effective floor area; room-assigned loads stay local.
        minute = int(env_conditions.get("minute", 0))
        self.last_internal_gains_w, internal_by_zone = self._active_internal_gains(minute)
        for name, gain_w in internal_by_zone.items():
            room_flux_w[name] += gain_w

        # Explicit Euler integration. All fluxes are calculated from the
        # beginning-of-step temperatures to avoid order-dependent updates.
        new_zone_temps = {}
        for name, net_flux_w in room_flux_w.items():
            delta_c = (
                net_flux_w * dt_seconds
                / self.room_thermal_capacity_j_per_k[name]
            )
            new_zone_temps[name] = _celsius_to_fahrenheit(
                zone_temps_c[name] + delta_c
            )

        if self.slab_capacity_j_per_k > 0.0:
            slab_delta_c = (
                slab_flux_w * dt_seconds / self.slab_capacity_j_per_k
            )
            self.slab_temp_f = _celsius_to_fahrenheit(
                slab_temp_c + slab_delta_c
            )

        self.zone_temps = new_zone_temps
        return self.zone_temps
