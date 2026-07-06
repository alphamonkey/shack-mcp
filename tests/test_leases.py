"""Single-owner device leases (M3). One radio, one collector at a time.

M5 adds priorities and cooperative preemption on top of this; the invariant
that matters now: a live owner is never silently displaced, a dead one
never blocks the device forever.
"""

from datetime import UTC, datetime, timedelta

import pytest

from shack_mcp.devices.leases import (
    LEASE_STALE_S,
    PRIORITY,
    acquire,
    ensure_device,
    lease_decision,
    preempt_requested,
    release,
    touch,
)
from shack_mcp.store.db import connect, init_db


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "leases.db")
    init_db(c)
    ensure_device(c, "rtlsdr-0", driver="rtlsdr")
    yield c
    c.close()


def _ago(seconds: float):
    then = datetime.now(UTC) - timedelta(seconds=seconds)
    return lambda: then


class TestAcquire:
    def test_free_device(self, conn):
        assert acquire(conn, "rtlsdr-0", owner="aprs") is True
        row = conn.execute("SELECT owner FROM leases WHERE device_id='rtlsdr-0'").fetchone()
        assert row == ("aprs",)

    def test_held_by_live_owner_refused(self, conn):
        acquire(conn, "rtlsdr-0", owner="aprs")
        assert acquire(conn, "rtlsdr-0", owner="scheduler") is False

    def test_reacquire_by_same_owner_is_idempotent(self, conn):
        acquire(conn, "rtlsdr-0", owner="aprs")
        assert acquire(conn, "rtlsdr-0", owner="aprs") is True

    def test_stale_lease_is_stolen(self, conn):
        acquire(conn, "rtlsdr-0", owner="aprs", now_fn=_ago(LEASE_STALE_S + 5))
        assert acquire(conn, "rtlsdr-0", owner="scheduler") is True
        row = conn.execute("SELECT owner FROM leases WHERE device_id='rtlsdr-0'").fetchone()
        assert row == ("scheduler",)


class TestLeaseDecision:
    """The pure priority matrix — challenge c05 rebuilds this."""

    def test_free_grants(self):
        assert lease_decision(None, None, None, "aprs", 50) == "grant"

    def test_own_lease_grants(self):
        assert lease_decision("aprs", 50, 5.0, "aprs", 50) == "grant"

    def test_stale_grants(self):
        assert lease_decision("aprs", 50, LEASE_STALE_S + 1, "hfmon", 30) == "grant"

    def test_higher_priority_preempts(self):
        assert lease_decision("aprs", 50, 5.0, "scheduler", 90) == "preempt"

    def test_equal_priority_waits(self):
        assert lease_decision("aprs", 50, 5.0, "other", 50) == "wait"

    def test_lower_priority_waits(self):
        assert lease_decision("aprs", 50, 5.0, "hfmon", 30) == "wait"


class TestPreemption:
    def test_higher_priority_leaves_a_note(self, conn):
        acquire(conn, "rtlsdr-0", owner="aprs", priority=PRIORITY["aprs_ambient"])
        ok = acquire(conn, "rtlsdr-0", owner="scheduler", priority=PRIORITY["sat_capture"])
        assert ok is False  # cooperative: no yank, just a mailbox note
        assert preempt_requested(conn, "rtlsdr-0", owner="aprs") == ("scheduler", 90)

    def test_lower_priority_leaves_no_note(self, conn):
        acquire(conn, "rtlsdr-0", owner="aprs", priority=50)
        acquire(conn, "rtlsdr-0", owner="hfmon", priority=30)
        assert preempt_requested(conn, "rtlsdr-0", owner="aprs") is None

    def test_note_is_for_the_holder_only(self, conn):
        acquire(conn, "rtlsdr-0", owner="aprs", priority=50)
        acquire(conn, "rtlsdr-0", owner="scheduler", priority=90)
        assert preempt_requested(conn, "rtlsdr-0", owner="scheduler") is None

    def test_yield_then_take_clears_the_note(self, conn):
        acquire(conn, "rtlsdr-0", owner="aprs", priority=50)
        acquire(conn, "rtlsdr-0", owner="scheduler", priority=90)
        release(conn, "rtlsdr-0", owner="aprs")  # holder yields
        assert acquire(conn, "rtlsdr-0", owner="scheduler", priority=90) is True
        assert preempt_requested(conn, "rtlsdr-0", owner="scheduler") is None
        row = conn.execute("SELECT owner, priority FROM leases").fetchone()
        assert row == ("scheduler", 90)


class TestTouchAndRelease:
    def test_touch_refreshes_heartbeat(self, conn):
        acquire(conn, "rtlsdr-0", owner="aprs", now_fn=_ago(30))
        before = conn.execute("SELECT heartbeat_at FROM leases").fetchone()[0]
        assert touch(conn, "rtlsdr-0", owner="aprs") is True
        after = conn.execute("SELECT heartbeat_at FROM leases").fetchone()[0]
        assert after > before

    def test_touch_by_non_owner_fails(self, conn):
        acquire(conn, "rtlsdr-0", owner="aprs")
        assert touch(conn, "rtlsdr-0", owner="scheduler") is False

    def test_release_frees_the_device(self, conn):
        acquire(conn, "rtlsdr-0", owner="aprs")
        release(conn, "rtlsdr-0", owner="aprs")
        assert acquire(conn, "rtlsdr-0", owner="scheduler") is True

    def test_release_by_non_owner_is_a_noop(self, conn):
        acquire(conn, "rtlsdr-0", owner="aprs")
        release(conn, "rtlsdr-0", owner="scheduler")
        assert acquire(conn, "rtlsdr-0", owner="scheduler") is False
