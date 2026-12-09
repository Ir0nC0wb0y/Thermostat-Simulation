# Thermostat-Simulation
I want to simulate a single set point automatic cutover thermostat. This is a simulation to model it.


## House geometry and passive physics diagnostics

Unassigned conditioned floor area is modeled as a separate aggregate zone on
each configured floor. By default it is split proportionally to the explicitly
defined room area on each floor. To override the split, set both
`unassigned_ground_area_ft2` and `unassigned_second_area_ft2` in `[house]`;
their sum must equal the unassigned portion of `conditioned_area_ft2`.

The simplified attic is inferred from the difference between ground- and
second-floor areas using equivalent-square footprints. The remaining area
outside the second-floor footprint is modeled as a triangular wedge with a
configurable rise. It is split into `attic_front` and `attic_rear` thermal
nodes. Rooms on the top configured floor are treated as directly roofed;
ground-floor rooms with ceilings above the default ceiling height are also
treated as direct-roof rooms. A room may explicitly set `direct_roof = true`.

Roof assembly resistances are independently configurable in `[house.roof]`
using SI R-values (m²·K/W): `attic_roof_r_value_si`,
`attic_ceiling_r_value_si`, and `direct_roof_r_value_si`.

Run the passive heat-flow diagnostic from the project root:

```powershell
python -m scripts.diagnose_passive_heat_flow --direction warm
python -m scripts.diagnose_passive_heat_flow --direction cold
```

The diagnostic CSV includes an explicit initial-state sample at minute 0 and
one sample after every completed time step, including the final duration.
