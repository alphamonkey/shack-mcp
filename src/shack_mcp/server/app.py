"""The MCP server: shack-mcp's stateless tool surface.

Design rules (Lesson 02):
- No LLM calls here. The model is the *client* on the other side of stdio.
- No state here. Every call opens a fresh WAL connection; collectors own
  the radios and this process can restart at any time without consequence.
- Docstrings below are the model-facing API. They are prescriptive about
  *when* to call each tool, not just what it does — the same tool-description
  discipline you'd apply building your own agents.
"""

import json
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from mcp.server.fastmcp import FastMCP

from shack_mcp.commands import captures as captures_mod
from shack_mcp.config import load_config
from shack_mcp.store import queries
from shack_mcp.store.db import connect

mcp = FastMCP("shack-mcp")


@contextmanager
def _db():
    conn = connect(load_config().db_path)
    try:
        yield conn
    finally:
        conn.close()


def _since(hours: float) -> datetime:
    return datetime.now(UTC) - timedelta(hours=hours)


def _known_downlink(tle_name: str) -> int | None:
    """Band-plan downlink for a TLE name, tolerant of 'NOAA 19' vs 'NOAA-19'."""
    from shack_mcp.bandplan import SATELLITE_HZ

    canon = "".join(c for c in tle_name.lower() if c.isalnum())
    for key, hz in SATELLITE_HZ.items():
        if "".join(c for c in key.lower() if c.isalnum()) in canon:
            return hz
    return None


@mcp.tool()
def search_aprs(
    since_hours: float = 1.0,
    callsign: str | None = None,
    lat: float | None = None,
    lon: float | None = None,
    radius_km: float | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Search decoded APRS frames heard by this station's receiver.

    Call this when the user asks who or what has been heard on 2m/VHF, where
    a specific station is or was, or anything about local packet activity.
    `callsign` matches base calls with any SSID ("K6XYZ" matches "K6XYZ-9").
    Provide lat+lon+radius_km together to restrict to a geographic area.
    Returns frames newest-first with position (may be null), comment, and
    digipeater path.
    """
    center = (lat, lon) if lat is not None and lon is not None else None
    with _db() as conn:
        return queries.search_aprs(
            conn,
            since=_since(since_hours),
            callsign=callsign,
            center=center,
            radius_km=radius_km,
            limit=limit,
        )


@mcp.tool()
def get_aprs_stations(since_hours: float = 1.0) -> list[dict[str, Any]]:
    """Summarize distinct APRS stations heard recently.

    Call this for overview questions ("who's on the air?", "how busy is 2m?")
    instead of search_aprs — it returns one row per station with last-heard
    time, frame count, and most recent position, newest first.
    """
    with _db() as conn:
        return queries.aprs_stations(conn, since=_since(since_hours))


@mcp.tool()
def predict_passes(
    satellite: str,
    hours: float = 24.0,
    min_elevation_deg: float = 10.0,
    freq_hz: int | None = None,
) -> list[dict[str, Any]]:
    """Predict upcoming passes of a satellite over this station.

    Call this for "when is the next ISS pass", "can I work AO-91 tonight",
    or any antenna/schedule planning. `satellite` is a NORAD id ("25544")
    or a case-insensitive name fragment ("iss", "ao-91"); an ambiguous
    fragment fails with the candidate list. Times are UTC. When the band
    plan knows the bird's downlink, every row carries known_downlink_hz —
    USE THAT for schedule_capture and freq_hz (the ISS packet digipeater
    is 145825000; 145800000 is its voice/SSTV downlink — decoders care).
    Pass `freq_hz` to include Doppler-corrected tuning at AOS/TCA/LOS.
    min_elevation_deg=10 hides horizon-scraping passes; raise it to 30+ for
    "worth grabbing the Arrow" quality. If results seem off, check
    tle_age_days — stale elements mean stale predictions (refresh with the
    `shack tles refresh` CLI; TLE fetching is not a server-side tool).
    """
    from shack_mcp.sky.doppler import doppler_shift_hz
    from shack_mcp.sky.passes import predict_passes as predict
    from shack_mcp.sky.tle_source import match_satellite

    cfg = load_config()
    now = datetime.now(UTC)
    with _db() as conn:
        tles = queries.latest_tles(conn)

    matches = match_satellite(tles, satellite)
    if not matches:
        raise ValueError(
            f"no TLE matches {satellite!r} — is the tles table empty? "
            "(run: shack tles refresh)"
        )
    if len(matches) > 1:
        raise ValueError(
            f"{satellite!r} is ambiguous: {sorted(t.name for t in matches)}"
        )

    tle = matches[0]
    downlink = _known_downlink(tle.name)
    out = []
    for p in predict(
        tle, cfg.lat, cfg.lon, cfg.alt_m,
        start=now, hours=hours, min_elevation_deg=min_elevation_deg,
    ):
        row: dict[str, Any] = {
            "satellite": p.name,
            "norad_id": p.norad_id,
            "aos_utc": p.aos_utc.isoformat(),
            "tca_utc": p.tca_utc.isoformat(),
            "los_utc": p.los_utc.isoformat(),
            "duration_s": int((p.los_utc - p.aos_utc).total_seconds()),
            "max_elevation_deg": p.max_el_deg,
            "aos_azimuth_deg": p.aos_az_deg,
            "los_azimuth_deg": p.los_az_deg,
            "tle_age_days": round((now - tle.epoch).total_seconds() / 86400, 1),
        }
        if downlink:
            row["known_downlink_hz"] = downlink
        if freq_hz:
            row["doppler_hz"] = {
                "aos": round(doppler_shift_hz(tle, cfg.lat, cfg.lon, cfg.alt_m, at=p.aos_utc, freq_hz=freq_hz)),
                "tca": round(doppler_shift_hz(tle, cfg.lat, cfg.lon, cfg.alt_m, at=p.tca_utc, freq_hz=freq_hz)),
                "los": round(doppler_shift_hz(tle, cfg.lat, cfg.lon, cfg.alt_m, at=p.los_utc, freq_hz=freq_hz)),
            }
        out.append(row)
    return out


@mcp.resource("shack://satellites")
def satellites_resource() -> str:
    """Satellites this station can predict: latest TLE per bird with age.

    Read this to learn which satellite names predict_passes will accept
    and whether the element sets are fresh (age > ~7 days degrades LEO
    predictions; refresh via the `shack tles refresh` CLI).
    """
    now = datetime.now(UTC)
    with _db() as conn:
        tles = queries.latest_tles(conn)
    sats = [
        {
            "name": t.name,
            "norad_id": t.norad_id,
            "tle_epoch": t.epoch.isoformat(),
            "tle_age_days": round((now - t.epoch).total_seconds() / 86400, 1),
        }
        for t in sorted(tles.values(), key=lambda t: t.name)
    ]
    return json.dumps({"count": len(sats), "satellites": sats}, indent=2)


@mcp.tool()
def schedule_capture(
    freq_hz: int,
    start_utc: str,
    duration_s: int,
    priority: int = 90,
    pass_id: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Schedule an RF recording (e.g. an ISS pass from predict_passes).

    Call this after choosing a pass: start_utc is ISO 8601 UTC (use the
    AOS), duration_s the pass length, freq_hz the pass's known_downlink_hz
    when predict_passes provides one. The scheduler daemon preempts ambient
    listening, records a WAV, and hands the radio back. Overlapping the
    existing schedule fails with the conflicting capture ids — cancel first
    or pick another pass. Pass an idempotency_key (the pass_id works well)
    so a retried call returns the same capture instead of double-booking.
    Priorities: 90 satellite, 70 operator request. Status flows
    scheduled -> recording -> done (wav_path) | failed (error).
    """
    start = datetime.fromisoformat(start_utc)
    if start.tzinfo is None:
        start = start.replace(tzinfo=UTC)
    if start <= datetime.now(UTC):
        raise ValueError(f"start_utc {start.isoformat()} is in the past")
    if not 1 <= duration_s <= 3600:
        raise ValueError("duration_s must be 1..3600")

    with _db() as conn:
        conn.execute("BEGIN IMMEDIATE")  # conflict check + insert, atomically
        try:
            if idempotency_key:
                row = conn.execute(
                    "SELECT capture_id FROM captures WHERE idempotency_key = ?",
                    (idempotency_key,),
                ).fetchone()
                if row:  # a retry must not collide with its own first attempt
                    return captures_mod.get_capture(conn, row[0])
            clashes = captures_mod.find_conflicts(conn, start, duration_s)
            if clashes:
                ids = [c["capture_id"] for c in clashes]
                raise ValueError(f"overlaps existing capture(s) {ids}")
            return captures_mod.create_capture(
                conn, freq_hz=freq_hz, start=start, duration_s=duration_s,
                priority=priority, pass_id=pass_id, idempotency_key=idempotency_key,
            )
        finally:
            conn.execute("COMMIT")


@mcp.tool()
def cancel_capture(capture_id: str) -> dict[str, Any]:
    """Cancel a *scheduled* capture. Fails once recording has started —
    by then the radio is already committed."""
    with _db() as conn:
        if not captures_mod.cancel_capture(conn, capture_id):
            cap = captures_mod.get_capture(conn, capture_id)
            state = cap["status"] if cap else "unknown capture_id"
            raise ValueError(f"cannot cancel: {state}")
        return captures_mod.get_capture(conn, capture_id)


@mcp.tool()
def list_captures(status: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    """Recent captures, newest first. Filter by status: scheduled |
    recording | done | failed | cancelled. done rows carry wav_path."""
    with _db() as conn:
        return captures_mod.list_captures(conn, status=status, limit=limit)


@mcp.tool()
def get_device_leases() -> list[dict[str, Any]]:
    """Who holds each radio right now, and who is asking for it.

    Call this to explain arbitration ("why did APRS stop?"): a fresh
    lease with preempt_requested_by set means a hand-off is in progress.
    """
    now = datetime.now(UTC)
    with _db() as conn:
        rows = conn.execute(
            """SELECT device_id, owner, priority, heartbeat_at,
                      preempt_requested_by, preempt_priority FROM leases"""
        ).fetchall()
    return [
        {
            "device_id": d, "owner": o, "priority": p,
            "heartbeat_age_s": round((now - datetime.fromisoformat(hb)).total_seconds(), 1),
            "preempt_requested_by": prb, "preempt_priority": prp,
        }
        for d, o, p, hb, prb, prp in rows
    ]


@mcp.tool()
def refresh_tles(group: str = "amateur", idempotency_key: str | None = None) -> dict[str, Any]:
    """Ask the scheduler daemon to fetch fresh TLEs from Celestrak.

    Returns a pending command_id immediately — the fetch happens in the
    scheduler collector (this server never touches the network). Verify
    later via shack://satellites ages. No-op protection: pass an
    idempotency_key to make retries return the same command.
    """
    from shack_mcp.commands.queue import enqueue

    with _db() as conn:
        cid = enqueue(conn, target="scheduler", verb="refresh_tles",
                      params={"group": group}, idempotency_key=idempotency_key)
        status = conn.execute(
            "SELECT status FROM commands WHERE command_id = ?", (cid,)
        ).fetchone()[0]
    return {"command_id": cid, "status": status,
            "note": "executed by the scheduler collector; check shack://satellites for fresh epochs"}


@mcp.tool()
def search_spots(
    since_hours: float = 1.0,
    band: str | None = None,
    mode: str | None = None,
    de_call: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Search decoded FT8/WSPR spots heard by the HF monitor.

    Call this for "who's on 20m", "any DX heard", or per-station history
    (de_call). band is like "20m"/"40m"; mode "ft8" | "wspr". For the
    which-bands-are-open overview call get_band_activity instead.
    """
    with _db() as conn:
        return queries.search_spots(conn, since=_since(since_hours), band=band,
                                    mode=mode, de_call=de_call, limit=limit)


@mcp.tool()
def get_band_activity(since_hours: float = 1.0) -> list[dict[str, Any]]:
    """Which HF bands are open right now, by evidence.

    One row per band+mode with decode count, distinct stations, and best
    SNR — busiest first. An empty result usually means the hfmonitor
    collector isn't running (check get_shack_status), not that every band
    is dead.
    """
    with _db() as conn:
        return queries.band_activity(conn, since=_since(since_hours))


@mcp.tool()
def park_band(band: str, idempotency_key: str | None = None) -> dict[str, Any]:
    """Pin the HF monitor to one band (stop rotating) until resume_rotation.

    Use when the user wants to watch a specific band ("sit on 20m").
    Executed by the hfmonitor collector between slots — allow ~30 s.
    """
    from shack_mcp.bandplan import FT8_DIAL_HZ

    if band not in FT8_DIAL_HZ:
        raise ValueError(f"unknown band {band!r}; have {sorted(FT8_DIAL_HZ)}")
    from shack_mcp.commands.queue import enqueue

    with _db() as conn:
        cid = enqueue(conn, target="hfmonitor", verb="park_band",
                      params={"band": band}, idempotency_key=idempotency_key)
    return {"command_id": cid, "status": "pending", "band": band}


@mcp.tool()
def resume_rotation(idempotency_key: str | None = None) -> dict[str, Any]:
    """Undo park_band: the HF monitor resumes rotating through all bands."""
    from shack_mcp.commands.queue import enqueue

    with _db() as conn:
        cid = enqueue(conn, target="hfmonitor", verb="resume_rotation",
                      idempotency_key=idempotency_key)
    return {"command_id": cid, "status": "pending"}


@mcp.resource("shack://bandplan")
def bandplan_resource() -> str:
    """The station's frequency knowledge: FT8/WSPR dials per band, band
    edges, and known satellite downlinks. Read this before picking any
    freq_hz by hand."""
    from shack_mcp import bandplan

    return json.dumps(
        {
            "ft8_dial_hz": bandplan.FT8_DIAL_HZ,
            "wspr_dial_hz": bandplan.WSPR_DIAL_HZ,
            "satellite_hz": bandplan.SATELLITE_HZ,
            "band_edges_hz": bandplan.BAND_EDGES_HZ,
        },
        indent=2,
    )


@mcp.tool()
def get_shack_status() -> dict[str, Any]:
    """Report shack health: per-table row counts and collector liveness.

    Call this FIRST when asked whether the shack, its collectors, or its
    radio hardware are up/running, or when other tools return stale or empty
    data — before any shell-level debugging (ps, lsusb, journalctl).
    A collector is alive if it heartbeated within the last 60 s. Note this
    reports effect, not cause: a dead 'aprs' collector usually means its
    radio chain (dongle/rtl_fm/direwolf) stopped, but says nothing about why.
    """
    with _db() as conn:
        return queries.shack_status(conn)


@mcp.resource("shack://status")
def status_resource() -> str:
    """Live shack health: table row counts and collector liveness/heartbeats.

    Read this when asked for the status or health of the shack, its
    collectors, or its radio hardware — before shell-level debugging.
    Liveness means a heartbeat within 60 s; it reports effect, not cause.
    (Same payload as the get_shack_status tool, kept as a resource so client
    apps can attach it as ambient context.)
    """
    with _db() as conn:
        return json.dumps(queries.shack_status(conn), indent=2)


def _forbid_unknown_args() -> None:
    """Make every tool reject unknown arguments instead of ignoring them.

    The SDK's generated argument models default to pydantic's extra="ignore",
    so a mistyped parameter name (hours vs since_hours) silently falls back
    to defaults — the worst failure mode for a model-facing API: plausible,
    wrong data. This reaches into SDK internals on purpose;
    tests/test_server.py::test_unknown_tool_args_are_rejected is the canary
    if an mcp upgrade moves the furniture.
    """
    for tool in mcp._tool_manager.list_tools():
        tool.fn_metadata.arg_model.model_config["extra"] = "forbid"
        tool.fn_metadata.arg_model.model_rebuild(force=True)


_forbid_unknown_args()


def run() -> None:
    """Serve MCP over stdio (invoked by `shack mcp`)."""
    mcp.run()
