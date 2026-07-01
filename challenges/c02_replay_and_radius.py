"""Challenge 02 — Replay clock + radius search (Lesson 02).

Implement both functions, then run:

    pytest -m challenge -k c02

Reference implementations exist in src/shack_mcp/ — no peeking until green.
"""

import sqlite3
from datetime import datetime


def sleep_intervals(offsets: list[float], speed: float) -> list[float]:
    """Per-frame sleeps for a fixture timeline scaled by `speed`.

    Requirements:
    - first frame never sleeps (0.0)
    - each later frame sleeps (its_offset - previous_offset) / speed
    - speed <= 0 means instant: all zeros
    """
    raise NotImplementedError("your turn — see docs/lessons/02-mcp-primitives.md")


def stations_within(
    conn: sqlite3.Connection,
    lat: float,
    lon: float,
    radius_km: float,
    since: datetime,
) -> list[str]:
    """Distinct source_calls with at least one position within radius_km.

    Requirements:
    - SQL prefilter with a lat/lon bounding box (degrees; remember the
      longitude delta needs dividing by cos(lat))
    - exact haversine check in Python on the survivors
    - rows with NULL lat/lon never match
    - earth radius: 6371.0 km
    """
    raise NotImplementedError("your turn — see docs/lessons/02-mcp-primitives.md")
