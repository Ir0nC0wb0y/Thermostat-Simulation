"""Unit tests for signed heat-flow paths in the passive house model."""
from dataclasses import replace
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import load_config  # noqa: E402
from src.house import House  # noqa: E402


def passive_house(initial_f=70.0):
    config = load_config(project_root=PROJECT_ROOT)
    house_config = replace(
        config.house,
        solar=replace(config.house.solar, enabled=False),
        internal_gains=replace(config.house.internal_gains, enabled=False),
    )
    return House(house_config, start_temp=initial_f)


def test_equal_temperature_passive_connections_have_zero_internal_flow():
    house = passive_house(70.0)
    house.update_physics({"outdoor_temp": 70.0}, relay_state=0)
    flows = house.last_heat_flows_w
    for room in flows["rooms"].values():
        assert abs(room["interroom"]) < 1e-10
        assert abs(room["slab"]) < 1e-10
        assert abs(room["attic_ceiling"]) < 1e-10
    assert abs(flows["slab"]["room_exchange"]) < 1e-10
    assert abs(flows["attic"]["ceiling"]) < 1e-10


def test_passive_room_and_attic_boundary_flows_follow_temperature_gradient():
    house = passive_house(70.0)
    house.update_physics({"outdoor_temp": 90.0}, relay_state=0)
    flows = house.last_heat_flows_w
    for room in flows["rooms"].values():
        assert room["envelope"] > 0.0
        assert room["infiltration"] > 0.0
    assert flows["attic"]["outdoor"] > 0.0

    cold_house = passive_house(70.0)
    cold_house.update_physics({"outdoor_temp": 40.0}, relay_state=0)
    cold_flows = cold_house.last_heat_flows_w
    for room in cold_flows["rooms"].values():
        assert room["envelope"] < 0.0
        assert room["infiltration"] < 0.0
    assert cold_flows["attic"]["outdoor"] < 0.0


def test_internal_connections_are_equal_and_opposite():
    house = passive_house(70.0)
    # Create a deliberate temperature gradient to exercise inter-room and slab paths.
    names = list(house.zone_temps)
    house.zone_temps[names[0]] = 80.0
    house.zone_temps[names[-1]] = 60.0
    house.slab_temp_f = 65.0
    house.attic_temp_f = 75.0
    house.update_physics({"outdoor_temp": 70.0}, relay_state=0)
    flows = house.last_heat_flows_w

    assert abs(sum(v["interroom"] for v in flows["rooms"].values())) < 1e-9
    assert abs(sum(v["slab"] for v in flows["rooms"].values()) + flows["slab"]["room_exchange"]) < 1e-9
    assert abs(sum(v["attic_ceiling"] for v in flows["rooms"].values()) + flows["attic"]["ceiling"]) < 1e-9


def test_warm_and_cold_outdoor_boundaries_move_all_equalized_nodes_in_expected_direction():
    warm = passive_house(70.0)
    for _ in range(60):
        warm.update_physics({"outdoor_temp": 90.0}, relay_state=0)
    assert all(temp > 70.0 for temp in warm.zone_temps.values())
    assert warm.slab_temp_f > 70.0
    assert warm.attic_temp_f > 70.0

    cold = passive_house(70.0)
    for _ in range(60):
        cold.update_physics({"outdoor_temp": 40.0}, relay_state=0)
    assert all(temp < 70.0 for temp in cold.zone_temps.values())
    assert cold.slab_temp_f < 70.0
    assert cold.attic_temp_f < 70.0


def test_whole_house_heat_flow_balances_to_external_boundary_and_sources():
    house = passive_house(70.0)
    # Deliberately nonuniform internal temperatures exercise internal paths.
    for index, name in enumerate(house.zone_temps):
        house.zone_temps[name] = 65.0 + index * 3.0
    house.slab_temp_f = 68.0
    house.attic_temp_f = 75.0
    house.update_physics({"outdoor_temp": 82.0}, relay_state=0)
    flows = house.last_heat_flows_w

    total_node_net = (
        sum(node["net"] for node in flows["rooms"].values())
        + flows["slab"]["net"]
        + flows["attic"]["net"]
    )
    expected_external = (
        sum(node["envelope"] + node["infiltration"] + node.get("direct_roof", 0.0) for node in flows["rooms"].values())
        + flows["attic"]["outdoor"]
    )
    assert abs(total_node_net - expected_external) < 1e-8
