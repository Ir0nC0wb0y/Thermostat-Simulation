# Phase 3 implementation notes

## Implemented

### Indoor sensor and measurement boundary
- `IdealSensorProvider` exposes only configured indoor sensor IDs and emits raw timestamped readings.
- `MeasurementSystem` owns acquisition cadence, weighted blending, history, and independent passive/heating/cooling rate estimation.
- The thermostat receives a prepared `Measurements` snapshot and has no direct access to the house model through the sensor provider.

### External weather information
- Actual environment weather is configured with intuitive daily minimum/maximum outdoor temperatures and their respective hours, plus solar intensity and daylight bounds.
- The environment constructs smooth daily temperature and solar curves from those parameters.
- `SimulationWeatherProvider` publishes separate current outdoor observations and future forecasts.
- Current conditions include outdoor temperature and solar loading, with observation and receipt timestamps. Current-condition updates are independently configurable at 15, 30, or 60 minutes.
- Each `WeatherForecast` contains exactly 25 hourly points, T=0 through T+24 hours. Each point contains outdoor temperature, solar loading, temperature uncertainty, and solar uncertainty.
- Forecast refresh cadence is configurable and refreshes on the hour. Current-condition and forecast schedules are independent.
- Forecast issuance errors are coherent across an issuance and bounded by the six parameters in `[environment.forecast]`. Uncertainty grows with forecast horizon.
- Current outdoor observation bias/noise is configured separately in `[environment.current_conditions_sensor]`.
- Forecast generation uses scenario configuration and does not read future actual weather arrays. A fixed random seed makes runs reproducible.
- The forecast's T=0 point captures the current observation at issuance. A newer current observation does not mutate an already-issued forecast.

## Deliberate current limits
- House physics and default indoor sensor acquisition remain at 60 seconds.
- Decision evaluation remains at the existing 60-second cadence; independent evaluation scheduling remains future work.
- Indoor sensors remain ideal. Noise/bias on indoor sensor providers can be added without moving filtering or averaging out of the measurement module.
- Cloud-cover forecast error is configured but not yet applied because actual environment cloud cover is not implemented.
- The legacy Smart controller still consumes a minute-interpolated, temperature-only compatibility view of the new forecast. The Smart algorithm has not yet been redesigned to consume current weather and all forecast fields.
- The current simulated weather model repeats its configured daily profile; fronts and changing cloud systems are future environment enhancements.

## Validation
- `python -m compileall -q src tests`: passed.
- `python -m pytest -q`: 78 passed.
- Full three-scenario simulation completed successfully.
- Matplotlib may emit its expected non-interactive backend warning in headless environments; plots and logs are saved.
