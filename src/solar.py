"""Generic solar position and simplified clear-sky surface gain model."""
from __future__ import annotations
from datetime import datetime
import math


def solar_position(local_datetime: datetime, latitude_deg: float, longitude_deg: float) -> tuple[float, float]:
    """Return solar elevation and azimuth (degrees clockwise from north)."""
    day = local_datetime.timetuple().tm_yday
    hour = local_datetime.hour + local_datetime.minute / 60 + local_datetime.second / 3600
    gamma = 2 * math.pi / 365 * (day - 1 + (hour - 12) / 24)
    eqtime = 229.18 * (0.000075 + 0.001868 * math.cos(gamma) - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2 * gamma) - 0.040849 * math.sin(2 * gamma))
    decl = (0.006918 - 0.399912 * math.cos(gamma) + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2 * gamma) + 0.000907 * math.sin(2 * gamma)
        - 0.002697 * math.cos(3 * gamma) + 0.00148 * math.sin(3 * gamma))
    # UTC offset is derived from the aware datetime; longitude shifts solar time.
    utc_offset_min = local_datetime.utcoffset().total_seconds() / 60 if local_datetime.utcoffset() else 0
    time_offset = eqtime + 4 * longitude_deg - utc_offset_min
    true_solar_min = (hour * 60 + time_offset) % 1440
    hour_angle = math.radians(true_solar_min / 4 - 180)
    lat = math.radians(latitude_deg)
    cos_zenith = math.sin(lat) * math.sin(decl) + math.cos(lat) * math.cos(decl) * math.cos(hour_angle)
    cos_zenith = max(-1.0, min(1.0, cos_zenith))
    zenith = math.acos(cos_zenith)
    elevation = 90 - math.degrees(zenith)
    azimuth = (math.degrees(math.atan2(math.sin(hour_angle), math.cos(hour_angle) * math.sin(lat) - math.tan(decl) * math.cos(lat))) + 180) % 360
    return elevation, azimuth


def surface_irradiance_w_m2(elevation_deg: float, azimuth_deg: float, orientation: str, peak_w_m2: float) -> float:
    """Simple clear-sky direct + diffuse irradiance on a roof or vertical wall."""
    if elevation_deg <= 0:
        return 0.0
    elev = math.radians(elevation_deg)
    az = math.radians(azimuth_deg)
    # Smooth atmospheric attenuation; deliberately a generic clear-sky estimate.
    air_mass = 1.0 / max(math.sin(elev), 0.08)
    dni = peak_w_m2 * math.exp(-0.12 * (air_mass - 1.0))
    diffuse = 0.10 * peak_w_m2 * math.sin(elev)
    if orientation == "roof":
        incidence = math.sin(elev)
    else:
        normal = {"north": 0, "east": 90, "south": 180, "west": 270}[orientation]
        incidence = max(0.0, math.cos(elev) * math.cos(az - math.radians(normal)))
    return max(0.0, dni * incidence + diffuse)
