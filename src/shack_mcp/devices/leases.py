"""Device leases, M5 edition: priorities + cooperative preemption.

One RTL-SDR tunes one place at a time, and several collectors want it.
The rules (Lesson 05):

- The claim decision is a pure function, `lease_decision` — grant if free,
  yours already, or the holder's heartbeat has gone stale (crashed owners
  never block the device forever); otherwise a higher-priority requester
  gets "preempt" and everyone else "wait".
- Preemption is COOPERATIVE. Nobody yanks a lease from a live owner —
  the requester leaves a note in the lease row's mailbox columns
  (preempt_requested_by/preempt_priority) and keeps retrying. The holder
  polls `preempt_requested()`, finishes its atom of work, releases, and
  waits its turn to reclaim. The stale-heartbeat steal is the backstop
  when a holder dies mid-yield.
- Everything runs inside BEGIN IMMEDIATE: check-then-write is atomic or
  it is a lie.

Standard priorities: sat_capture(90) > operator_manual(70) >
aprs_ambient(50) > hf_rotation(30).
"""

import sqlite3
from datetime import UTC, datetime
from typing import Callable

LEASE_STALE_S = 60

PRIORITY = {
    "sat_capture": 90,
    "operator_manual": 70,
    "aprs_ambient": 50,
    "hf_rotation": 30,
}

_now = lambda: datetime.now(UTC)  # noqa: E731 — default injectable clock


def lease_decision(
    holder: str | None,
    holder_priority: int | None,
    heartbeat_age_s: float | None,
    requester: str,
    priority: int,
) -> str:
    """The priority matrix: 'grant', 'preempt', or 'wait'.

    Pure and side-effect free — challenge c05 has you rebuild it.
    """
    if holder is None or holder == requester:
        return "grant"
    if heartbeat_age_s is not None and heartbeat_age_s >= LEASE_STALE_S:
        return "grant"  # stale steal: the holder stopped breathing
    if priority > (holder_priority or 0):
        return "preempt"
    return "wait"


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
    """Claim the device. On 'preempt' the mailbox note is left and False
    returned — retry after the holder yields."""
    now = now_fn()
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            "SELECT owner, priority, heartbeat_at FROM leases WHERE device_id = ?",
            (device_id,),
        ).fetchone()
        holder = holder_prio = age = None
        if row is not None:
            holder, holder_prio = row[0], row[1]
            age = (now - datetime.fromisoformat(row[2])).total_seconds()

        decision = lease_decision(holder, holder_prio, age, owner, priority)
        if decision == "preempt":
            conn.execute(
                """UPDATE leases SET preempt_requested_by = ?, preempt_priority = ?
                   WHERE device_id = ?""",
                (owner, priority, device_id),
            )
            return False
        if decision == "wait":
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


def preempt_requested(
    conn: sqlite3.Connection, device_id: str, owner: str
) -> tuple[str, int] | None:
    """The holder's mailbox: who wants my device, and how badly?"""
    row = conn.execute(
        """SELECT preempt_requested_by, preempt_priority FROM leases
           WHERE device_id = ? AND owner = ? AND preempt_requested_by IS NOT NULL""",
        (device_id, owner),
    ).fetchone()
    return (row[0], row[1]) if row else None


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


def release(
    conn: sqlite3.Connection,
    device_id: str,
    owner: str,
    now_fn: Callable[[], datetime] = _now,
) -> None:
    """Give the device up — or *hand it off* if someone left a preempt note.

    Without the hand-off there's a livelock: the yielder's next acquire
    grabs the freed device microseconds later, and the preemptor's polling
    loop never wins the race. Transferring the lease directly to the
    requester makes yield->takeover deterministic. (Found by the threaded
    arbitration test; the single-threaded one couldn't see it.)
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            """SELECT preempt_requested_by, preempt_priority FROM leases
               WHERE device_id = ? AND owner = ?""",
            (device_id, owner),
        ).fetchone()
        if row is None:
            return
        requester, req_priority = row
        if requester is None:
            conn.execute("DELETE FROM leases WHERE device_id = ?", (device_id,))
            return
        now = now_fn().isoformat()
        conn.execute(
            """UPDATE leases SET owner = ?, priority = ?, acquired_at = ?,
               heartbeat_at = ?, preempt_requested_by = NULL, preempt_priority = NULL
               WHERE device_id = ?""",
            (requester, req_priority, now, now, device_id),
        )
    finally:
        conn.execute("COMMIT")
