from dataclasses import replace
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import load_config
from src.house import House


def test_air_and_mass_are_separate_states():
    config = load_config(project_root=PROJECT_ROOT)
    house = House(config.house, start_temp=72.0)
    assert set(house.zone_temps) == set(house.zone_mass_temps)
    assert house.room_air_capacity_j_per_k["living_room"] < house.room_mass_capacity_j_per_k["living_room"]
    house.update_physics({"outdoor_temp": 72.0, "minute": 600}, relay_state=1)
    assert house.zone_temps["living_room"] > 72.0
    assert house.zone_mass_temps["living_room"] < house.zone_temps["living_room"]


def test_fan_moves_air_without_directly_conditioning_mass():
    config = load_config(project_root=PROJECT_ROOT)
    house = House(config.house, start_temp=72.0)
    house.zone_temps["bedroom_2"] = 90.0
    before_mass = dict(house.zone_mass_temps)
    house.update_physics({"outdoor_temp": 72.0, "minute": 720}, relay_state=2)
    assert house.zone_temps["bedroom_2"] < 90.0
    assert abs(house.zone_mass_temps["bedroom_2"] - before_mass["bedroom_2"]) < 0.1


def test_unassigned_area_remains_aggregate_zone():
    config = load_config(project_root=PROJECT_ROOT)
    house = House(config.house)
    assert "__unmodeled_ground__" in house.zone_temps
    assert "__unmodeled_ground__" in house.zone_mass_temps


def test_roof_solar_heats_attic_node_before_upstairs_mass():
    config = load_config(project_root=PROJECT_ROOT)
    house = House(config.house, start_temp=72.0)
    before_upstairs_mass = house.zone_mass_temps["bedroom_2"]
    house.update_physics(
        {
            "outdoor_temp": 72.0,
            "minute": 12 * 60,
            "scenario_date": "2026-06-21",
            "solar_weather_factor": 1.0,
        },
        relay_state=0,
    )
    assert house.last_attic_solar_gain_w > 0.0
    assert house.attic_temp_f > 72.0
    # The roof gain is not assigned directly to an upstairs room mass.
    assert house.zone_mass_temps["bedroom_2"] < before_upstairs_mass + 0.1


def test_attic_ceiling_transfer_is_shared_across_top_floor():
    config = load_config(project_root=PROJECT_ROOT)
    house = House(config.house, start_temp=72.0)
    house.attic_temp_f = 100.0
    before = dict(house.zone_mass_temps)
    house.update_physics({"outdoor_temp": 72.0, "minute": 720}, relay_state=0)
    assert house.last_attic_to_ceiling_w > 0.0
    assert house.zone_mass_temps["bedroom_2"] > before["bedroom_2"]
    assert house.zone_mass_temps["bedroom_3"] > before["bedroom_3"]
