"""Pass prediction: when is a satellite above our horizon, and where.

skyfield does the heavy lifting (SGP4 propagation + event finding); this
module turns its events into storable rows. `elevation_crossings` is the
from-scratch version of the AOS/LOS search — a coarse elevation grid plus
linear interpolation — kept as a reference for challenge c04 and used in
tests to cross-validate skyfield's answers. If you ever must schedule
without skyfield (microcontroller, exam conditions), that's the algorithm.

Writer discipline: the sky family (CLI `shack passes`, later the M5
scheduler) owns the passes table. The MCP server calls predict_passes()
but never stores — it computes and returns.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from skyfield.api import EarthSatellite, load, wgs84

from shack_mcp.sky.tle_source import Tle

_ts = load.timescale(builtin=True)  # no ephemeris downloads; SGP4 needs none

RISE, CULMINATE, SET = 0, 1, 2


@dataclass(frozen=True, slots=True)
class SatPass:
    pass_id: str
    norad_id: int
    name: str
    aos_utc: datetime
    tca_utc: datetime
    los_utc: datetime
    max_el_deg: float
    aos_az_deg: float
    los_az_deg: float
    tle_epoch: datetime


def _observer(lat: float, lon: float, alt_m: float):
    return wgs84.latlon(lat, lon, elevation_m=alt_m)


def elevation_at(tle: Tle, lat: float, lon: float, alt_m: float, at: datetime) -> float:
    """Elevation (degrees) of the satellite at one instant. Negative = below horizon."""
    sat = EarthSatellite(tle.line1, tle.line2, tle.name, _ts)
    alt, _az, _d = (sat - _observer(lat, lon, alt_m)).at(_ts.from_datetime(at)).altaz()
    return alt.degrees


def elevation_crossings(
    samples: list[tuple[float, float]], threshold: float
) -> list[tuple[float, float]]:
    """AOS/LOS times from a coarse (t_seconds, elevation_deg) grid.

    Linear interpolation at each sign change of (elevation - threshold);
    only complete rise->fall pairs count, so a pass already in progress at
    the first sample (or still up at the last) is dropped. Challenge c04
    has you rebuild this.
    """
    crossings: list[tuple[float, float]] = []
    aos: float | None = None
    for (t0, e0), (t1, e1) in zip(samples, samples[1:]):
        d0, d1 = e0 - threshold, e1 - threshold
        if d0 < 0 <= d1:  # rising through threshold
            aos = t0 + (t1 - t0) * (-d0) / (d1 - d0)
        elif d0 >= 0 > d1 and aos is not None:  # falling through
            los = t0 + (t1 - t0) * d0 / (d0 - d1)
            crossings.append((aos, los))
            aos = None
    return crossings


def predict_passes(
    tle: Tle,
    lat: float,
    lon: float,
    alt_m: float,
    start: datetime,
    hours: float,
    min_elevation_deg: float = 10.0,
) -> list[SatPass]:
    """All complete passes above min_elevation_deg in [start, start+hours)."""
    sat = EarthSatellite(tle.line1, tle.line2, tle.name, _ts)
    obs = _observer(lat, lon, alt_m)
    diff = sat - obs
    t0 = _ts.from_datetime(start)
    t1 = _ts.from_datetime(start + timedelta(hours=hours))
    times, events = sat.find_events(obs, t0, t1, altitude_degrees=min_elevation_deg)

    def altaz(t):
        alt, az, _ = diff.at(t).altaz()
        return alt.degrees, az.degrees

    passes: list[SatPass] = []
    aos_t = tca_t = None
    for t, event in zip(times, events):
        if event == RISE:
            aos_t = t
        elif event == CULMINATE and aos_t is not None:
            tca_t = t
        elif event == SET and aos_t is not None and tca_t is not None:
            aos, tca, los = (x.utc_datetime() for x in (aos_t, tca_t, t))
            max_el, _ = altaz(tca_t)
            _, aos_az = altaz(aos_t)
            _, los_az = altaz(t)
            passes.append(
                SatPass(
                    pass_id=f"{tle.norad_id}:{aos:%Y%m%dT%H%M}",
                    norad_id=tle.norad_id,
                    name=tle.name,
                    aos_utc=aos,
                    tca_utc=tca,
                    los_utc=los,
                    max_el_deg=round(max_el, 1),
                    aos_az_deg=round(aos_az, 1),
                    los_az_deg=round(los_az, 1),
                    tle_epoch=tle.epoch,
                )
            )
            aos_t = tca_t = None
    return passes


def store_passes(conn, passes: list[SatPass], computed_at: datetime | None = None) -> int:
    """Upsert by pass_id: recomputing with a fresher TLE updates in place."""
    computed = (computed_at or datetime.now(UTC)).isoformat()
    for p in passes:
        conn.execute(
            """INSERT OR REPLACE INTO passes
               (pass_id, norad_id, name, aos_utc, tca_utc, los_utc,
                max_el_deg, aos_az_deg, los_az_deg, tle_epoch, computed_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                p.pass_id,
                p.norad_id,
                p.name,
                p.aos_utc.isoformat(),
                p.tca_utc.isoformat(),
                p.los_utc.isoformat(),
                p.max_el_deg,
                p.aos_az_deg,
                p.los_az_deg,
                p.tle_epoch.isoformat(),
                computed,
            ),
        )
    return len(passes)
