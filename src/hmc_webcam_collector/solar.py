"""Sun elevation, used to sort frames into day and night.

NOAA's low-accuracy solar position equations: good to a few tenths of a
degree, which is far more than the day/night split needs. No refraction
correction.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone


def sun_elevation_deg(lat: float, lon: float, ts: float) -> float:
    """Sun elevation in degrees above the horizon at unix time `ts` (UTC)."""
    dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    day_of_year = dt.timetuple().tm_yday
    hours = dt.hour + dt.minute / 60 + dt.second / 3600

    # fractional year, radians
    g = 2 * math.pi / 365 * (day_of_year - 1 + (hours - 12) / 24)
    eqtime_min = 229.18 * (
        0.000075
        + 0.001868 * math.cos(g)
        - 0.032077 * math.sin(g)
        - 0.014615 * math.cos(2 * g)
        - 0.040849 * math.sin(2 * g)
    )
    decl = (
        0.006918
        - 0.399912 * math.cos(g)
        + 0.070257 * math.sin(g)
        - 0.006758 * math.cos(2 * g)
        + 0.000907 * math.sin(2 * g)
        - 0.002697 * math.cos(3 * g)
        + 0.00148 * math.sin(3 * g)
    )
    true_solar_min = (hours * 60 + eqtime_min + 4 * lon) % 1440
    hour_angle = math.radians(true_solar_min / 4 - 180)
    lat_r = math.radians(lat)
    cos_zenith = math.sin(lat_r) * math.sin(decl) + math.cos(lat_r) * math.cos(decl) * math.cos(
        hour_angle
    )
    return 90 - math.degrees(math.acos(max(-1.0, min(1.0, cos_zenith))))


def is_night(lat: float, lon: float, ts: float, threshold_deg: float) -> bool:
    return sun_elevation_deg(lat, lon, ts) < threshold_deg
