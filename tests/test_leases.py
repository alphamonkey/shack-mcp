"""Single-owner device leases (M3). One radio, one collector at a time.

M5 adds priorities and cooperative preemption on top of this; the invariant
that matters now: a live owner is never silently displaced, a dead one
never blocks the device forever.
"""

from datetime import UTC, datetime, timedelta

import pytest

from shack_mcp.devices.leases import LEASE_STALE_S, acquire, ensure_device, release, touch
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
