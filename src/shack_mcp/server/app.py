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


@mcp.resource("shack://status")
def status_resource() -> str:
    """Live shack health: table row counts and collector liveness/heartbeats."""
    with _db() as conn:
        return json.dumps(queries.shack_status(conn), indent=2)


def run() -> None:
    """Serve MCP over stdio (invoked by `shack mcp`)."""
    mcp.run()
