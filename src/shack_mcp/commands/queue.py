"""The command queue: how the stateless server asks collectors to act.

The MCP server may not touch radios or fetch from the internet — it writes
a command row and returns its id; the scheduler collector claims and
executes it. Idempotency keys make tool retries safe: the same key returns
the same command_id instead of enqueueing twice. TTLs stop a command that
nobody claimed in time from firing hours late (a capture command executed
after its pass is worse than none).
"""

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any, Callable

_now = lambda: datetime.now(UTC)  # noqa: E731

DEFAULT_TTL_S = 3600
_COLS = ("command_id", "idempotency_key", "target", "verb", "params_json", "status")


def enqueue(
    conn: sqlite3.Connection,
    target: str,
    verb: str,
    params: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    ttl_s: int = DEFAULT_TTL_S,
    now_fn: Callable[[], datetime] = _now,
) -> int:
    """Queue a command; returns its id (the existing one on a repeated key)."""
    now = now_fn()
    cur = conn.execute(
        """INSERT OR IGNORE INTO commands
           (idempotency_key, target, verb, params_json, created_at, expires_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (
            idempotency_key,
            target,
            verb,
            json.dumps(params or {}),
            now.isoformat(),
            (now + timedelta(seconds=ttl_s)).isoformat(),
        ),
    )
    if cur.rowcount == 1:
        return cur.lastrowid
    return conn.execute(
        "SELECT command_id FROM commands WHERE idempotency_key = ?",
        (idempotency_key,),
    ).fetchone()[0]


def claim_next(
    conn: sqlite3.Connection, target: str, now_fn: Callable[[], datetime] = _now
) -> dict[str, Any] | None:
    """Atomically claim the oldest live pending command for `target`."""
    now = now_fn().isoformat()
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            """SELECT command_id, idempotency_key, target, verb, params_json, status
               FROM commands
               WHERE target = ? AND status = 'pending'
                 AND (expires_at IS NULL OR expires_at > ?)
               ORDER BY command_id LIMIT 1""",
            (target, now),
        ).fetchone()
        if row is None:
            return None
        conn.execute(
            "UPDATE commands SET status = 'claimed', claimed_at = ? WHERE command_id = ?",
            (now, row[0]),
        )
        cmd = dict(zip(_COLS, row))
        cmd["params"] = json.loads(cmd.pop("params_json"))
        return cmd
    finally:
        conn.execute("COMMIT")


def finish(
    conn: sqlite3.Connection,
    command_id: int,
    status: str = "done",
    result: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        "UPDATE commands SET status = ?, result_json = ? WHERE command_id = ?",
        (status, json.dumps(result or {}), command_id),
    )


def expire_stale(conn: sqlite3.Connection, now_fn: Callable[[], datetime] = _now) -> int:
    """Sweep pending commands past their TTL; returns how many died unclaimed."""
    cur = conn.execute(
        "UPDATE commands SET status = 'expired' WHERE status = 'pending' AND expires_at <= ?",
        (now_fn().isoformat(),),
    )
    return cur.rowcount
