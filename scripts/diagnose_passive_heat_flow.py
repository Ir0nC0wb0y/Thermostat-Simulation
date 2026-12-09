"""Run a controlled, passive heat-flow diagnostic without changing the main sim.

From the project root:
    python -m scripts.diagnose_passive_heat_flow --direction warm
    python -m scripts.diagnose_passive_heat_flow --direction cold

All room, slab, and attic nodes start at the same temperature. HVAC, solar,
and internal gains are disabled. The CSV records signed heat flow by path;
positive values mean heat enters the named node.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import replace
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import load_config  # noqa: E402
from src.house import House  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--direction", choices=("warm", "cold"), default="warm")
    parser.add_argument("--initial-f", type=float, default=70.0)
    parser.add_argument("--outdoor-f", type=float, default=None)
    parser.add_argument("--hours", type=float, default=6.0)
    parser.add_argument("--dt-seconds", type=float, default=60.0)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    if args.hours <= 0 or args.dt_seconds <= 0:
        parser.error("--hours and --dt-seconds must be positive")
    outdoor_f = args.outdoor_f
    if outdoor_f is None:
        outdoor_f = args.initial_f + 20.0 if args.direction == "warm" else args.initial_f - 20.0
    if (args.direction == "warm" and outdoor_f <= args.initial_f) or (
        args.direction == "cold" and outdoor_f >= args.initial_f
    ):
        parser.error("Outdoor temperature must be above initial-f for warm, below for cold")

    config = load_config(project_root=PROJECT_ROOT)
    house_config = replace(
        config.house,
        solar=replace(config.house.solar, enabled=False),
        internal_gains=replace(config.house.internal_gains, enabled=False),
    )
    house = House(house_config, start_temp=args.initial_f, start_attic_temp=outdoor_f)

    output = args.output or (PROJECT_ROOT / "output" / "diagnostics" / f"passive_{args.direction}.csv")
    output.parent.mkdir(parents=True, exist_ok=True)

    node_start = {**house.zone_temps, "slab": house.slab_temp_f, **house.attic_temps_f}
    rows = []
    steps = round(args.hours * 3600.0 / args.dt_seconds)

    def record(time_minutes: float) -> None:
        flows = house.last_heat_flows_w
        room_flows = flows.get("rooms", {})
        for name, temperature in house.zone_temps.items():
            rows.append({"time_minutes": time_minutes, "node": name, "temperature_f": temperature, **room_flows.get(name, {})})
        rows.append({"time_minutes": time_minutes, "node": "slab", "temperature_f": house.slab_temp_f, **flows.get("slab", {})})
        attic_flows = flows.get("attics", {})
        for name, temperature in house.attic_temps_f.items():
            rows.append({"time_minutes": time_minutes, "node": name, "temperature_f": temperature, **attic_flows.get(name, {})})

    # Explicit initial-state sample. It is not a post-update temperature.
    house.last_heat_flows_w = {}
    record(0.0)
    for step in range(1, steps + 1):
        minute = step * args.dt_seconds / 60.0
        house.update_physics({"outdoor_temp": outdoor_f, "minute": minute}, relay_state=0, dt_seconds=args.dt_seconds)
        record(minute)

    fieldnames = sorted({key for row in rows for key in row})
    with output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Direction: {args.direction}")
    print(f"Initial conditioned/slab temperature: {args.initial_f:.2f} °F")
    print(f"Initial attic temperature: {outdoor_f:.2f} °F")
    print(f"Outdoor temperature: {outdoor_f:.2f} °F")
    print(f"Duration: {args.hours:g} hours; step: {args.dt_seconds:g} seconds")
    print("\nNode temperature changes:")
    final_nodes = {**house.zone_temps, "slab": house.slab_temp_f, **house.attic_temps_f}
    for name, initial in node_start.items():
        final = final_nodes[name]
        trend = "warmed" if final > initial else "cooled" if final < initial else "unchanged"
        print(f"  {name:24s} {initial:7.3f} -> {final:7.3f} °F  ({trend}, {final-initial:+.3f} °F)")
    print(f"\nHeat-flow log: {output}")
    print("CSV sign convention: positive = heat entering the named node.")


if __name__ == "__main__":
    main()
