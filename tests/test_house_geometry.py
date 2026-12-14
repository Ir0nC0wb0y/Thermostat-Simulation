from dataclasses import replace
from pathlib import Path
import math
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import load_config
from src.house import House, ATTIC_NODE_NAMES


def test_unassigned_area_is_separate_and_split_proportionally_by_floor():
    config = load_config(project_root=PROJECT_ROOT)
    house = House(config.house)

    assert "__unmodeled_ground__" in house.zone_areas_m2
    assert "__unmodeled_second__" in house.zone_areas_m2
    assert math.isclose(
        house.zone_areas_m2["__unmodeled_ground__"]
        / house.zone_areas_m2["__unmodeled_second__"],
        845 / 300,
        rel_tol=1e-9,
    )
    assert math.isclose(sum(house.zone_areas_m2.values()), config.house.conditioned_area_m2)
    assert math.isclose(house.zone_areas_m2["kitchen"], config.house.rooms["kitchen"].area_m2)


def test_attic_is_two_wedge_nodes_with_consistent_geometry():
    config = load_config(project_root=PROJECT_ROOT)
    house = House(config.house)

    assert set(house.attic_temps_f) == set(ATTIC_NODE_NAMES)
    assert house.attic_plan_area_m2 > 0
    assert house.attic_volume_m3 > 0
    assert math.isclose(house.attic_volume_m3, house.attic_plan_area_m2 * config.house.roof.attic_rise_m / 2)
    assert math.isclose(house.attic_floor_area_m2, house.attic_plan_area_m2)
    assert math.isclose(house.attic_capacity_j_per_k, sum(house.attic_capacity_by_node_j_per_k.values()))


def test_high_ceiling_direct_roof_room_has_no_attic_ceiling_connection():
    config = load_config(project_root=PROJECT_ROOT)
    house = House(config.house)
    assert "living_room" in house.direct_roof_ua_by_zone
    assert all("living_room" not in links for links in house.attic_room_conductance_by_node.values())
    assert house.direct_roof_ua_by_zone["living_room"] > 0


def test_roof_assemblies_have_independent_resistances():
    config = load_config(project_root=PROJECT_ROOT)
    roof = config.house.roof
    assert roof.attic_roof_r_value_si != roof.attic_ceiling_r_value_si
    assert roof.direct_roof_r_value_si != roof.attic_roof_r_value_si
    house = House(config.house)
    assert math.isclose(
        house.attic_outdoor_conductance_w_per_k,
        house.attic_roof_area_m2 / roof.attic_roof_r_value_si,
        rel_tol=1e-9,
    )
    assert math.isclose(
        house.attic_ceiling_conductance_w_per_k,
        house.attic_floor_area_m2 / roof.attic_ceiling_r_value_si,
        rel_tol=1e-9,
    )


def test_explicit_unassigned_floor_area_override_is_honored(tmp_path):
    import shutil

    shutil.copy2(PROJECT_ROOT / "config.toml", tmp_path / "config.toml")
    shutil.copy2(PROJECT_ROOT / "thermostat.toml", tmp_path / "thermostat.toml")
    shutil.copy2(PROJECT_ROOT / "environment.toml", tmp_path / "environment.toml")
    house_text = (PROJECT_ROOT / "house.toml").read_text()
    house_text = house_text.replace(
        'unassigned_area_distribution = "proportional"',
        'unassigned_second_area_ft2 = 100',
    )
    (tmp_path / "house.toml").write_text(house_text)
    config = load_config(project_root=tmp_path)
    house = House(config.house)

    assert math.isclose(house.zone_areas_m2["__unmodeled_second__"] / 0.09290304, 100.0)
    assert math.isclose(house.zone_areas_m2["__unmodeled_ground__"] / 0.09290304, 505.0)


def test_attic_starts_at_outdoor_temperature_when_supplied():
    config = load_config(project_root=PROJECT_ROOT)
    house = House(config.house, start_temp=72.0, start_attic_temp=48.5)
    assert house.zone_temps["kitchen"] == 72.0
    assert house.slab_temp_f == 72.0
    assert all(temp == 48.5 for temp in house.attic_temps_f.values())


def test_similar_floor_areas_use_standard_attic_above_second_floor():
    config = load_config(project_root=PROJECT_ROOT)
    # 845 + 30 = 875 ft² ground; 300 + 575 = 875 ft² second.
    balanced_house_config = replace(
        config.house,
        remainder_area_by_floor_m2={
            "ground": 30 * 0.09290304,
            "second": 575 * 0.09290304,
        },
    )
    house = House(balanced_house_config)
    assert house.attic_geometry_mode == "standard"
    assert math.isclose(house.attic_plan_area_m2, house.second_floor_area_m2)
    assert "bedroom_2" in house.attic_ground_zone_areas
    assert "bedroom_2" not in house.direct_roof_area_by_zone
    assert "living_room" in house.direct_roof_area_by_zone
