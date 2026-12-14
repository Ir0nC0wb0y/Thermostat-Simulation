"""Forecast-provider interfaces and temporary simulation forecast adapter.

The current adapter preserves the legacy perfect-forecast behavior while
keeping forecast delivery outside the actual environment. It is intentionally
an unrealistic baseline and will be replaced by an independent, imperfect
forecast model.
"""


class PerfectSimulationForecastProvider:
    """Temporary adapter exposing future scenario temperatures as a forecast."""

    def __init__(self, environment, horizon_minutes: int = 12 * 60):
        self._environment = environment
        self.horizon_minutes = int(horizon_minutes)

    def get_forecast(self, current_minute: int):
        end_minute = min(
            current_minute + self.horizon_minutes,
            self._environment.total_minutes,
        )
        return self._environment.outdoor_temps[current_minute:end_minute]
