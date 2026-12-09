"""Physical-model smoke tests.

Run from the project root:

    python tests/test_house_physics.py

The project root is derived from this file, so the test can also be launched
from another working directory.
"""

from dataclasses import replace
from pathlib import Path
import math
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import load_config, RoomConfig  # noqa: E402
from src.house import (  # noqa: E402
    House,
    AIR_DENSITY_KG_M3,
    AIR_SPECIFIC_HEAT_J_KG_K,
    ENVELOPE_UA_W_M2_K,
    INFILTRATION_ACH,
    SLAB_THICKNESS_M,
    CONCRETE_VOLUMETRIC_HEAT_CAPACITY_J_M3_K,
    SYNTHETIC_GROUND_ZONE,
)


def average_temperature(house):
    return sum(house.zone_temps.values()) / len(house.zone_temps)


def run_baseline_tests(config):
    house_config = config.house
    house = House(house_config, start_temp=72.0)

    # Geometry and remainder allocation.
    assert set(house_config.rooms).issubset(house.zone_temps)
    assert math.isclose(
        sum(house.zone_areas_m2.values()),
        house_config.conditioned_area_m2,
        rel_tol=1e-9,
    )
    assert math.isclose(
        sum(house.zone_volumes_m3.values()),
        house_config.volume_m3,
        rel_tol=1e-9,
    )

    # Remainder area belongs to ground-floor space, not upstairs rooms.
    configured_ground_area = sum(
        room.area_m2
        for room in house_config.rooms.values()
        if room.floor == "ground"
    )
    effective_ground_area = sum(
        area
        for name, area in house.zone_areas_m2.items()
        if house.zone_floors[name] == "ground"
    )
    assert math.isclose(
        effective_ground_area,
        configured_ground_area + house_config.remainder_area_by_floor_m2.get("ground", 0.0),
        rel_tol=1e-9,
    )

    # Each zone retains one combined air + effective building-mass node.
    assert all(
        capacity > 0
        for capacity in house.room_thermal_capacity_j_per_k.values()
    )
    assert house.total_room_thermal_capacity_j_per_k > 0

    # Whole-house envelope UA is based on conditioned floor area.
    expected_envelope_ua = (
        ENVELOPE_UA_W_M2_K * house_config.conditioned_area_m2
    )
    assert math.isclose(
        house.total_envelope_ua_w_per_k,
        expected_envelope_ua,
        rel_tol=1e-9,
    )

    # Whole-house infiltration UA is derived from ACH and house volume.
    volume_flow = INFILTRATION_ACH * house_config.volume_m3 / 3600.0
    expected_air_ua = (
        AIR_DENSITY_KG_M3 * AIR_SPECIFIC_HEAT_J_KG_K * volume_flow
    )
    assert math.isclose(
        house.total_air_exchange_ua_w_per_k,
        expected_air_ua,
        rel_tol=1e-9,
    )

    # Slab is a separate node with an independently calculated capacity.
    expected_slab_capacity = (
        house.slab_area_m2
        * SLAB_THICKNESS_M
        * CONCRETE_VOLUMETRIC_HEAT_CAPACITY_J_M3_K
    )
    assert house.slab_area_m2 > 0
    assert math.isclose(
        house.slab_capacity_j_per_k,
        expected_slab_capacity,
        rel_tol=1e-9,
    )

    # Free-floating house: with warm outdoor air and no HVAC, indoor
    # temperatures should rise. Solar input is deliberately ignored.
    free_float = House(house_config, start_temp=72.0)
    initial_average = average_temperature(free_float)
    for _ in range(24 * 60):
        free_float.update_physics(
            {"outdoor_temp": 90.0, "solar_load": 100_000.0},
            relay_state=0,
        )
    assert average_temperature(free_float) > initial_average
    assert free_float.slab_temp_f > 72.0

    # Heating should raise the room temperatures under a cold outdoor load.
    heating = House(house_config, start_temp=60.0)
    initial_average = average_temperature(heating)
    for _ in range(60):
        heating.update_physics({"outdoor_temp": 40.0}, relay_state=1)
    assert average_temperature(heating) > initial_average

    # Cooling should lower the room temperatures under a hot outdoor load.
    cooling = House(house_config, start_temp=85.0)
    initial_average = average_temperature(cooling)
    for _ in range(60):
        cooling.update_physics({"outdoor_temp": 95.0}, relay_state=-1)
    assert average_temperature(cooling) < initial_average

    # Fan-only mode must not apply heating or cooling capacity.
    # Fan-only applies no HVAC heating/cooling capacity. Disable internal
    # gains here so this legacy neutral-condition smoke test remains isolated.
    fan_config = replace(
        house_config,
        internal_gains=replace(house_config.internal_gains, enabled=False),
    )
    fan_only = House(fan_config, start_temp=72.0)
    fan_only.update_physics({"outdoor_temp": 72.0}, relay_state=2)
    assert math.isclose(average_temperature(fan_only), 72.0, abs_tol=1e-10)


def run_basement_allocation_test(config):
    """Verify unassigned area remains a separate zone on the configured floor."""

    original = config.house
    basement_area = 30.0
    remainder_area = 50.0

    basement_room = RoomConfig(
        name="basement_test",
        floor="basement",
        area_m2=basement_area,
        ceiling_height_m=original.default_ceiling_height_m,
        exposure=("north",),
        sensor_height_m=None,
    )

    basement_only = replace(
        original,
        rooms={"basement_test": basement_room},
        conditioned_area_m2=basement_area + remainder_area,
        remainder_area_m2=remainder_area,
        remainder_area_by_floor_m2={"basement": remainder_area},
    )

    house = House(basement_only, start_temp=70.0)

    assert house.foundation_type == "basement"
    assert math.isclose(
        house.zone_areas_m2["basement_test"],
        basement_area,
        rel_tol=1e-9,
    )
    assert "__unmodeled_basement__" in house.zone_areas_m2
    assert math.isclose(
        house.zone_areas_m2["__unmodeled_basement__"],
        remainder_area,
        rel_tol=1e-9,
    )
    assert math.isclose(
        house.slab_area_m2,
        basement_area + remainder_area,
        rel_tol=1e-9,
    )


def main():
    config = load_config(project_root=PROJECT_ROOT)

    print(f"Project root: {PROJECT_ROOT}")
    print(f"Foundation: {House(config.house).foundation_type}")
    print(f"Conditioned area: {config.house.conditioned_area_m2:.2f} m²")
    print(f"Conditioned volume: {config.house.volume_m3:.2f} m³")

    house = House(config.house)
    print("\nThermal model summary:")
    print(
        f"  Room thermal capacity: "
        f"{house.total_room_thermal_capacity_j_per_k / 1e6:.2f} MJ/K"
    )
    print(
        f"  Slab thermal capacity: "
        f"{house.slab_capacity_j_per_k / 1e6:.2f} MJ/K"
    )
    print(
        f"  Envelope UA: {house.total_envelope_ua_w_per_k:.1f} W/K"
    )
    print(
        f"  Infiltration UA: {house.total_air_exchange_ua_w_per_k:.1f} W/K"
    )
    print(f"  Slab area: {house.slab_area_m2:.2f} m²")

    run_baseline_tests(config)
    run_basement_allocation_test(config)

    print("\nAll house physics tests passed.")


if __name__ == "__main__":
    main()
