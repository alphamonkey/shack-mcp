"""M5 MCP control surface: schedule/cancel/list captures, leases, refresh_tles."""

from datetime import UTC, datetime, timedelta

import pytest

from shack_mcp.devices.leases import acquire, ensure_device
from shack_mcp.store.db import connect, init_db


@pytest.fixture()
def m5_db(tmp_path, monkeypatch):
    db = tmp_path / "m5.db"
    conn = connect(db)
    init_db(conn)
    ensure_device(conn, "rtlsdr-0", driver="rtlsdr")
    conn.close()
    monkeypatch.setenv("SHACK_DB_PATH", str(db))
    return db


def _tomorrow(minutes: float = 0):
    return (datetime.now(UTC) + timedelta(days=1, minutes=minutes)).isoformat()


class TestScheduleCapture:
    def test_schedule_and_list(self, m5_db):
        from shack_mcp.server.app import list_captures, schedule_capture

        cap = schedule_capture(freq_hz=145_825_000, start_utc=_tomorrow(),
                               duration_s=600, pass_id="25544:x")
        assert cap["status"] == "scheduled"
        assert list_captures(status="scheduled")[0]["capture_id"] == cap["capture_id"]

    def test_retry_with_key_is_idempotent(self, m5_db):
        from shack_mcp.server.app import schedule_capture

        kw = dict(freq_hz=145_825_000, start_utc=_tomorrow(), duration_s=600,
                  idempotency_key="pass-25544")
        assert schedule_capture(**kw)["capture_id"] == schedule_capture(**kw)["capture_id"]

    def test_overlap_rejected_with_ids(self, m5_db):
        from shack_mcp.server.app import schedule_capture

        first = schedule_capture(freq_hz=145_825_000, start_utc=_tomorrow(),
                                 duration_s=600)
        with pytest.raises(ValueError, match=first["capture_id"]):
            schedule_capture(freq_hz=137_100_000, start_utc=_tomorrow(minutes=5),
                             duration_s=600)

    def test_past_start_rejected(self, m5_db):
        from shack_mcp.server.app import schedule_capture

        with pytest.raises(ValueError, match="past"):
            schedule_capture(freq_hz=145_825_000,
                             start_utc="2020-01-01T00:00:00+00:00", duration_s=60)


class TestCancelAndLeases:
    def test_cancel_then_cancel_again(self, m5_db):
        from shack_mcp.server.app import cancel_capture, schedule_capture

        cap = schedule_capture(freq_hz=145_825_000, start_utc=_tomorrow(), duration_s=60)
        assert cancel_capture(cap["capture_id"])["status"] == "cancelled"
        with pytest.raises(ValueError, match="cancelled"):
            cancel_capture(cap["capture_id"])

    def test_get_device_leases(self, m5_db):
        from shack_mcp.server.app import get_device_leases

        conn = connect(m5_db)
        acquire(conn, "rtlsdr-0", owner="aprs", priority=50)
        acquire(conn, "rtlsdr-0", owner="scheduler", priority=90)  # leaves note
        conn.close()

        (lease,) = get_device_leases()
        assert lease["owner"] == "aprs"
        assert lease["preempt_requested_by"] == "scheduler"


class TestRefreshTles:
    def test_enqueues_pending_command(self, m5_db):
        from shack_mcp.server.app import refresh_tles

        out = refresh_tles()
        assert out["status"] == "pending"

        conn = connect(m5_db)
        verb = conn.execute("SELECT verb FROM commands").fetchone()[0]
        conn.close()
        assert verb == "refresh_tles"

    def test_idempotency_key_reuses_command(self, m5_db):
        from shack_mcp.server.app import refresh_tles

        a = refresh_tles(idempotency_key="daily")
        b = refresh_tles(idempotency_key="daily")
        assert a["command_id"] == b["command_id"]
