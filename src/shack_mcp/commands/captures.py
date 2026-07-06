"""Capture bookkeeping: scheduled recordings and their lifecycle.

Status flow: scheduled -> recording -> done|failed, or scheduled ->
cancelled. The MCP server creates and cancels; the scheduler collector
does everything else. `overlaps`/`find_conflicts` guard the schedule —
one radio can't record two things at once, and rejecting at scheduling
time beats discovering it at AOS (challenge c05 rebuilds the interval
logic; half-open [start, end) so back-to-back captures are legal).
"""

import sqlite3
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Callable

_now = lambda: datetime.now(UTC)  # noqa: E731

_COLS = (
    "capture_id", "idempotency_key", "pass_id", "freq_hz", "mode", "antenna",
    "scheduled_start", "duration_s", "priority", "status", "wav_path", "error",
)


def overlaps(a_start: datetime, a_dur_s: float, b_start: datetime, b_dur_s: float) -> bool:
    """Half-open interval intersection: [start, start+dur) x2."""
    return a_start < b_start + timedelta(seconds=b_dur_s) and b_start < a_start + timedelta(
        seconds=a_dur_s
    )


def find_conflicts(
    conn: sqlite3.Connection, start: datetime, duration_s: float
) -> list[dict[str, Any]]:
    """Scheduled/recording captures that would collide with [start, start+duration)."""
    rows = conn.execute(
        """SELECT capture_id, scheduled_start, duration_s, freq_hz, status FROM captures
           WHERE status IN ('scheduled', 'recording')"""
    ).fetchall()
    out = []
    for cid, s, dur, freq, status in rows:
        if overlaps(datetime.fromisoformat(s), dur, start, duration_s):
            out.append(
                {"capture_id": cid, "scheduled_start": s, "duration_s": dur,
                 "freq_hz": freq, "status": status}
            )
    return out


def create_capture(
    conn: sqlite3.Connection,
    freq_hz: int,
    start: datetime,
    duration_s: int,
    priority: int,
    mode: str = "wav",
    pass_id: str | None = None,
    antenna: str | None = None,
    idempotency_key: str | None = None,
    now_fn: Callable[[], datetime] = _now,
) -> dict[str, Any]:
    """Insert a scheduled capture; a repeated idempotency_key returns the
    existing row instead of double-booking the radio."""
    now = now_fn().isoformat()
    capture_id = str(uuid.uuid4())
    cur = conn.execute(
        """INSERT OR IGNORE INTO captures
           (capture_id, idempotency_key, pass_id, freq_hz, mode, antenna,
            scheduled_start, duration_s, priority, status, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'scheduled', ?, ?)""",
        (capture_id, idempotency_key, pass_id, freq_hz, mode, antenna,
         start.isoformat(), duration_s, priority, now, now),
    )
    if cur.rowcount == 0:  # idempotency_key hit: hand back the original
        capture_id = conn.execute(
            "SELECT capture_id FROM captures WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()[0]
    return get_capture(conn, capture_id)


def get_capture(conn: sqlite3.Connection, capture_id: str) -> dict[str, Any]:
    row = conn.execute(
        f"SELECT {', '.join(_COLS)} FROM captures WHERE capture_id = ?", (capture_id,)
    ).fetchone()
    return dict(zip(_COLS, row)) if row else None


def list_captures(
    conn: sqlite3.Connection, status: str | None = None, limit: int = 50
) -> list[dict[str, Any]]:
    sql = f"SELECT {', '.join(_COLS)} FROM captures"
    params: list[Any] = []
    if status:
        sql += " WHERE status = ?"
        params.append(status)
    sql += " ORDER BY scheduled_start DESC LIMIT ?"
    params.append(limit)
    return [dict(zip(_COLS, r)) for r in conn.execute(sql, params).fetchall()]


def cancel_capture(
    conn: sqlite3.Connection, capture_id: str, now_fn: Callable[[], datetime] = _now
) -> bool:
    """Cancel iff still scheduled. False = too late (or unknown id)."""
    cur = conn.execute(
        """UPDATE captures SET status = 'cancelled', updated_at = ?
           WHERE capture_id = ? AND status = 'scheduled'""",
        (now_fn().isoformat(), capture_id),
    )
    return cur.rowcount == 1


def due_captures(
    conn: sqlite3.Connection, now_fn: Callable[[], datetime] = _now, lead_s: float = 30.0
) -> list[dict[str, Any]]:
    """Scheduled captures whose start is within lead_s (USB re-open, lease
    negotiation, and rtl_fm spin-up all eat into the lead time)."""
    horizon = (now_fn() + timedelta(seconds=lead_s)).isoformat()
    rows = conn.execute(
        f"""SELECT {', '.join(_COLS)} FROM captures
            WHERE status = 'scheduled' AND scheduled_start <= ?
            ORDER BY scheduled_start""",
        (horizon,),
    ).fetchall()
    return [dict(zip(_COLS, r)) for r in rows]


def mark_capture(
    conn: sqlite3.Connection,
    capture_id: str,
    status: str,
    wav_path: str | None = None,
    error: str | None = None,
    now_fn: Callable[[], datetime] = _now,
) -> None:
    conn.execute(
        """UPDATE captures SET status = ?, wav_path = COALESCE(?, wav_path),
           error = COALESCE(?, error), updated_at = ? WHERE capture_id = ?""",
        (status, wav_path, error, now_fn().isoformat(), capture_id),
    )
