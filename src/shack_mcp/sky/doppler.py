"""Doppler shift for a satellite downlink.

Physics in one line: shift = -(range_rate / c) * frequency. Range rate is
the radial component of relative velocity — the dot product of the
position and velocity vectors of (satellite minus observer), divided by
the distance. Positive range rate = receding = tune lower.

Challenge c04 rebuilds this from sampled ranges (finite differences);
this module is the exact vector version.
"""

from datetime import datetime

import numpy as np
from skyfield.api import EarthSatellite, load, wgs84

from shack_mcp.sky.tle_source import Tle

C_M_S = 299_792_458.0

_ts = load.timescale(builtin=True)


def _relative(tle: Tle, lat: float, lon: float, alt_m: float, at: datetime):
    sat = EarthSatellite(tle.line1, tle.line2, tle.name, _ts)
    obs = wgs84.latlon(lat, lon, elevation_m=alt_m)
    return (sat - obs).at(_ts.from_datetime(at))


def slant_range_km(tle: Tle, lat: float, lon: float, alt_m: float, at: datetime) -> float:
    """Straight-line distance observer -> satellite."""
    return float(np.linalg.norm(_relative(tle, lat, lon, alt_m, at).position.km))


def range_rate_m_s(tle: Tle, lat: float, lon: float, alt_m: float, at: datetime) -> float:
    """Radial velocity in m/s. Positive = receding."""
    pv = _relative(tle, lat, lon, alt_m, at)
    pos = pv.position.km
    vel = pv.velocity.km_per_s
    return float(np.dot(pos, vel) / np.linalg.norm(pos)) * 1000.0


def doppler_shift_hz(
    tle: Tle, lat: float, lon: float, alt_m: float, at: datetime, freq_hz: float
) -> float:
    """Received-minus-transmitted frequency. Positive while approaching."""
    return -range_rate_m_s(tle, lat, lon, alt_m, at) / C_M_S * freq_hz
