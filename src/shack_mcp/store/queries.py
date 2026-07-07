"""Read-side queries — what the MCP tools call.

Pure functions over a connection: no state, no config, trivially testable.
The radius search is a bounding-box SQL prefilter + exact haversine in Python
(SQLite has no trig by default) — challenge c02 has you rebuild it.
"""

import json
import math
from datetime import UTC, datetime
from typing import Any

EARTH_RADIUS_KM = 6371.0
HEARTBEAT_ALIVE_S = 60


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def search_aprs(
    conn,
    since: datetime,
    callsign: str | None = None,
    center: tuple[float, float] | None = None,
    radius_km: float | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Decoded frames since `since`, optionally by callsign and/or radius."""
    sql = """SELECT source_call, received_at, lat, lon, altitude_m, symbol,
                    comment, path, info
             FROM aprs_frames WHERE received_at >= ?"""
    params: list[Any] = [since.isoformat()]

    if callsign:
        sql += " AND (source_call = ? OR source_call LIKE ?)"
        params += [callsign, f"{callsign}-%"]

    if center is not None and radius_km is not None:
        # Bounding-box prefilter: cheap index-friendly cut before exact math.
        lat0, lon0 = center
        dlat = math.degrees(radius_km / EARTH_RADIUS_KM)
        dlon = dlat / max(math.cos(math.radians(lat0)), 1e-6)
        sql += " AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?"
        params += [lat0 - dlat, lat0 + dlat, lon0 - dlon, lon0 + dlon]

    sql += " ORDER BY received_at DESC LIMIT ?"
    params.append(limit)

    cols = [
        "source_call", "received_at", "lat", "lon", "altitude_m",
        "symbol", "comment", "path", "info",
    ]
    rows = [dict(zip(cols, r)) for r in conn.execute(sql, params).fetchall()]

    if center is not None and radius_km is not None:
        lat0, lon0 = center
        rows = [
            r for r in rows
            if r["lat"] is not None
            and _haversine_km(lat0, lon0, r["lat"], r["lon"]) <= radius_km
        ]
    return rows


def aprs_stations(conn, since: datetime) -> list[dict[str, Any]]:
    """Distinct stations heard since `since`, with last position, newest first."""
    rows = conn.execute(
        """SELECT source_call,
                  MAX(received_at) AS last_heard,
                  COUNT(*) AS frames
           FROM aprs_frames WHERE received_at >= ?
           GROUP BY source_call ORDER BY last_heard DESC""",
        (since.isoformat(),),
    ).fetchall()

    stations = []
    for call, last_heard, frames in rows:
        pos = conn.execute(
            """SELECT lat, lon FROM aprs_frames
               WHERE source_call = ? AND lat IS NOT NULL
               ORDER BY received_at DESC LIMIT 1""",
            (call,),
        ).fetchone()
        stations.append(
            {
                "callsign": call,
                "last_heard": last_heard,
                "frames": frames,
                "lat": pos[0] if pos else None,
                "lon": pos[1] if pos else None,
            }
        )
    return stations


def search_spots(
    conn,
    since: datetime,
    band: str | None = None,
    mode: str | None = None,
    de_call: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """FT8/WSPR decodes since `since`, newest first."""
    sql = """SELECT slot_utc, mode, band, dial_freq_hz, audio_freq_hz,
                    snr_db, dt_s, message, de_call, grid
             FROM spots WHERE slot_utc >= ?"""
    params: list[Any] = [since.isoformat()]
    for col, val in (("band", band), ("mode", mode), ("de_call", de_call)):
        if val:
            sql += f" AND {col} = ?"
            params.append(val)
    sql += " ORDER BY slot_utc DESC LIMIT ?"
    params.append(limit)
    cols = ["slot_utc", "mode", "band", "dial_freq_hz", "audio_freq_hz",
            "snr_db", "dt_s", "message", "de_call", "grid"]
    return [dict(zip(cols, r)) for r in conn.execute(sql, params).fetchall()]


def band_activity(conn, since: datetime) -> list[dict[str, Any]]:
    """Per band+mode: decode volume, distinct stations, best signal."""
    rows = conn.execute(
        """SELECT band, mode, COUNT(*), COUNT(DISTINCT de_call),
                  MAX(snr_db), MAX(slot_utc)
           FROM spots WHERE slot_utc >= ?
           GROUP BY band, mode ORDER BY COUNT(*) DESC""",
        (since.isoformat(),),
    ).fetchall()
    cols = ["band", "mode", "spots", "stations", "best_snr_db", "latest_slot"]
    return [dict(zip(cols, r)) for r in rows]


def latest_tles(conn) -> dict[int, "Tle"]:
    """Newest element set per satellite, keyed by NORAD id."""
    from shack_mcp.sky.tle_source import Tle

    rows = conn.execute(
        """SELECT norad_id, name, epoch, line1, line2
           FROM tles t
           WHERE epoch = (SELECT MAX(epoch) FROM tles WHERE norad_id = t.norad_id)"""
    ).fetchall()
    return {
        norad: Tle(norad, name, datetime.fromisoformat(epoch), l1, l2)
        for norad, name, epoch, l1, l2 in rows
    }


def shack_status(conn) -> dict[str, Any]:
    """Row counts + collector liveness — feeds shack://status and `shack status`."""
    tables = ("aprs_frames", "spots", "tles", "passes", "captures", "commands")
    rows = {
        t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables
    }
    now = datetime.now(UTC)
    collectors = []
    for collector, pid, hb, state in conn.execute(
        "SELECT collector, pid, heartbeat_at, state_json FROM collector_heartbeats"
    ).fetchall():
        age = (now - datetime.fromisoformat(hb)).total_seconds()
        collectors.append(
            {
                "collector": collector,
                "pid": pid,
                "heartbeat_age_s": round(age, 1),
                "alive": age < HEARTBEAT_ALIVE_S,
                "state": json.loads(state),
            }
        )
    return {"rows": rows, "collectors": collectors}
