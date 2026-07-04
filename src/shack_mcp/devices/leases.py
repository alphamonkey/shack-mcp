"""Device leases, M3 edition: single owner, heartbeat, stale-steal.

The claim runs inside BEGIN IMMEDIATE so two collectors racing for the
same dongle serialize on SQLite's write lock — check-then-write is atomic
or it is a lie. A lease whose heartbeat is older than LEASE_STALE_S is
treated as abandoned (owner crashed without release) and may be taken.

M5 extends this with priorities and a preemption mailbox; the schema
already carries those columns.
"""

import sqlite3
from datetime import UTC, datetime
from typing import Callable

LEASE_STALE_S = 60

_now = lambda: datetime.now(UTC)  # noqa: E731 — default injectable clock


def ensure_device(
    conn: sqlite3.Connection, device_id: str, driver: str, serial: str | None = None
) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO devices (device_id, driver, serial) VALUES (?, ?, ?)",
        (device_id, driver, serial),
    )


def acquire(
    conn: sqlite3.Connection,
    device_id: str,
    owner: str,
    priority: int = 50,
    now_fn: Callable[[], datetime] = _now,
) -> bool:
    """Claim the device. True on success (including re-acquire by owner)."""
    now = now_fn()
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            "SELECT owner, heartbeat_at FROM leases WHERE device_id = ?",
            (device_id,),
        ).fetchone()
        if row is not None and row[0] != owner:
            age = (now - datetime.fromisoformat(row[1])).total_seconds()
            if age < LEASE_STALE_S:
                return False
        conn.execute(
            """INSERT INTO leases (device_id, owner, priority, acquired_at, heartbeat_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(device_id) DO UPDATE SET
                   owner = excluded.owner,
                   priority = excluded.priority,
                   acquired_at = excluded.acquired_at,
                   heartbeat_at = excluded.heartbeat_at,
                   preempt_requested_by = NULL,
                   preempt_priority = NULL""",
            (device_id, owner, priority, now.isoformat(), now.isoformat()),
        )
        return True
    finally:
        conn.execute("COMMIT")


def touch(
    conn: sqlite3.Connection,
    device_id: str,
    owner: str,
    now_fn: Callable[[], datetime] = _now,
) -> bool:
    """Refresh the heartbeat. False means we no longer hold the lease."""
    cur = conn.execute(
        "UPDATE leases SET heartbeat_at = ? WHERE device_id = ? AND owner = ?",
        (now_fn().isoformat(), device_id, owner),
    )
    return cur.rowcount == 1


def release(conn: sqlite3.Connection, device_id: str, owner: str) -> None:
    conn.execute(
        "DELETE FROM leases WHERE device_id = ? AND owner = ?", (device_id, owner)
    )
