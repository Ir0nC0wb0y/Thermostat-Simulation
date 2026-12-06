from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import load_config
from src.house import House


def test_solar_radiation_heats_attic_and_top_floor():
    config = load_config(project_root=PROJECT_ROOT)
    house = House(config.house, start_temp=72.0)
    initial_attic = house.attic_temp_f
    initial_top_floor = {
        name: house.zone_temps[name]
        for name in house.top_floor_zone_shares
    }

    for minute in range(11 * 60, 14 * 60):
        house.update_physics(
            {
                "outdoor_temp": 72.0,
                "minute": minute,
                "scenario_date": "2026-06-21",
                "solar_weather_factor": 1.0,
            },
            relay_state=0,
        )

    assert house.last_solar_gains_w > 0.0
    assert house.attic_temp_f > initial_attic
    assert any(
        house.zone_temps[name] > initial_top_floor[name]
        for name in initial_top_floor
    )


def test_room_model_remains_single_node_per_zone():
    config = load_config(project_root=PROJECT_ROOT)
    house = House(config.house)

    assert set(house.zone_temps) == set(house.room_thermal_capacity_j_per_k)
    assert not hasattr(house, "zone_mass_temps")
    assert house.attic_capacity_j_per_k > 0.0
