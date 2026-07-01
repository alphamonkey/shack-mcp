"""Challenge 01 — Idempotent ingest (Lesson 01).

Implement the two functions below, then run:

    pytest -m challenge -k c01

Reference implementations exist in src/shack_mcp/ — no peeking until green.
"""

import sqlite3
from datetime import datetime

from shack_mcp.models import AprsFrame


def frame_id(source_call: str, info: str, received_at: datetime) -> str:
    """Stable content hash identifying an APRS frame.

    Requirements (see tests/challenges/test_c01.py):
    - sha256 hex digest (64 chars)
    - identical (source, info) within the same 30-second bucket -> same id
    - the bucket is derived from the Unix timestamp: int(ts / 30)
    - format hashed: "{source}|{info}|{bucket}" encoded utf-8
    """
    raise NotImplementedError("your turn — see docs/lessons/01-architecture.md")


def ingest(conn: sqlite3.Connection, frame: AprsFrame) -> bool:
    """Insert a frame idempotently. Return True if a row was written.

    Requirements:
    - INSERT OR IGNORE into aprs_frames (schema: see src/shack_mcp/store/db.py)
    - a second call with the same frame writes nothing and returns False
    - hint: cursor.rowcount
    """
    raise NotImplementedError("your turn — see docs/lessons/01-architecture.md")
