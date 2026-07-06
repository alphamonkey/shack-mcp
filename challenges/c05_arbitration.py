"""Challenge 05 — lease decisions + capture overlap (Lesson 05).

Implement both functions, then run:

    pytest -m challenge -k c05

Reference implementations exist in src/shack_mcp/ — no peeking until green.
These two pure functions are the entire brain of hardware arbitration;
everything else in M5 is plumbing around them.
"""

from datetime import datetime


def lease_decision(
    holder: str | None,
    holder_priority: int | None,
    heartbeat_age_s: float | None,
    requester: str,
    priority: int,
) -> str:
    """The device-lease priority matrix: return 'grant', 'preempt', or 'wait'.

    Requirements:
    - no holder (holder is None) -> 'grant'
    - the requester already holds it -> 'grant' (re-acquire is idempotent)
    - the holder's heartbeat_age_s >= 60 -> 'grant' (stale steal: a crashed
      owner must never block the device forever)
    - requester's priority strictly greater than the holder's -> 'preempt'
      (cooperative: the caller leaves a mailbox note, nobody gets yanked)
    - anything else -> 'wait' (equal priority does NOT preempt)
    """
    raise NotImplementedError


def overlaps(
    a_start: datetime, a_dur_s: float, b_start: datetime, b_dur_s: float
) -> bool:
    """Do two capture windows collide? Half-open intervals [start, start+dur).

    Requirements:
    - overlap means the intersection is non-empty
    - touching endpoints do NOT overlap: a capture ending exactly when the
      next begins is legal back-to-back scheduling
    """
    raise NotImplementedError
