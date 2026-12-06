"""Smoke tests for loading the Thermostat Simulation configuration.

Run from the project root with:

    python tests/test_config.py

The project root is derived from this file's location, so the script can
also be launched while the current working directory is elsewhere.
"""

from pathlib import Path
import math
import sys


# tests/ is directly beneath the project root.
PROJECT_ROOT = Path(__file__).resolve().parents[1]

# Make the project root importable when this file is run as a script.
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import load_config  # noqa: E402


def main() -> None:
    # Explicitly tell the loader where the project root is. It will find
    # config.toml and house.toml there.
    config = load_config(project_root=PROJECT_ROOT)
    house = config.house

    print(f"Project root: {PROJECT_ROOT}")
    print(f"Default ceiling: {house.default_ceiling_height_m:.4f} m")

    print("\nRooms:")
    for name, room in house.rooms.items():
        print(
            f"{name:15} "
            f"Area: {room.area_m2:8.2f} m²  "
            f"Ceiling: {room.ceiling_height_m:6.3f} m  "
            f"Volume: {room.volume_m3:8.2f} m³"
        )

    print(f"\nConditioned area: {house.conditioned_area_m2:.2f} m²")
    print(f"Remainder area:   {house.remainder_area_m2:.2f} m²")

    volume_ft3 = house.volume_m3 / 0.028316846592

    print(f"\nTotal house volume: {house.volume_m3:.3f} m³")
    print(f"Total house volume: {volume_ft3:.1f} ft³")

    # Checks for the current house.toml values.
    assert math.isclose(
        house.default_ceiling_height_m,
        8 * 0.3048,
    ), "Default ceiling height should be 8 ft."

    assert math.isclose(
        house.rooms["living_room"].ceiling_height_m,
        12 * 0.3048,
    ), "Living room ceiling height should be 12 ft."

    assert math.isclose(
        house.rooms["kitchen"].ceiling_height_m,
        8 * 0.3048,
    ), "Kitchen should inherit the 8 ft default ceiling height."

    assert math.isclose(
        house.remainder_area_m2 / 0.09290304,
        605.0,
        rel_tol=1e-9,
    ), "Unmodeled conditioned area should be 605 ft²."

    assert math.isclose(
        volume_ft3,
        15500.0,
        rel_tol=1e-9,
    ), "Total conditioned volume should be 15,500 ft³."

    print("\nAll configuration tests passed.")


if __name__ == "__main__":
    main()
