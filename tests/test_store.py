"""Storage core: WAL discipline and idempotent writes.

House law: stable IDs + INSERT OR IGNORE means a replayed/digipeated/retried
ingest is a no-op, and a retried command never double-fires.
"""

from datetime import UTC, datetime

import pytest

from shack_mcp.models import AprsFrame, Spot, frame_id, spot_id
from shack_mcp.store.db import connect, init_db

T0 = datetime(2026, 7, 1, 12, 0, 5, tzinfo=UTC)


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "test.db")
    init_db(c)
    yield c
    c.close()


def make_frame(source="K6XYZ-9", info="!3745.00N/12225.00W>hello", at=T0):
    return AprsFrame(
        frame_id=frame_id(source, info, at),
        received_at=at,
        source_call=source,
        dest="APRS",
        path="WIDE1-1",
        info=info,
        lat=37.75,
        lon=-122.45,
        altitude_m=None,
        symbol="/>",
        comment="hello",
        raw_hex=None,
        collector="test",
    )


class TestConnection:
    def test_wal_mode(self, conn):
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"

    def test_busy_timeout_set(self, conn):
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] >= 30_000

    def test_expected_tables_exist(self, conn):
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        names = {r[0] for r in rows}
        for table in (
            "aprs_frames",
            "spots",
            "tles",
            "passes",
            "captures",
            "commands",
            "devices",
            "leases",
            "collector_heartbeats",
        ):
            assert table in names, f"missing table {table}"


class TestIdempotentIngest:
    def test_insert_frame_returns_true_then_false(self, conn):
        from shack_mcp.store.db import insert_frame

        f = make_frame()
        assert insert_frame(conn, f) is True
        assert insert_frame(conn, f) is False
        count = conn.execute("SELECT COUNT(*) FROM aprs_frames").fetchone()[0]
        assert count == 1

    def test_digipeated_duplicate_within_bucket_deduped(self, conn):
        from shack_mcp.store.db import insert_frame

        # Same frame heard 10 s apart via a digipeater: same 30 s bucket.
        insert_frame(conn, make_frame(at=T0))
        insert_frame(conn, make_frame(at=T0.replace(second=15)))
        count = conn.execute("SELECT COUNT(*) FROM aprs_frames").fetchone()[0]
        assert count == 1

    def test_insert_spot_idempotent(self, conn):
        from shack_mcp.store.db import insert_spot

        slot = datetime(2026, 7, 1, 12, 0, 0, tzinfo=UTC)
        s = Spot(
            spot_id=spot_id("ft8", slot, 14_074_000, "CQ JA1ABC PM95"),
            mode="ft8",
            slot_utc=slot,
            band="20m",
            dial_freq_hz=14_074_000,
            audio_freq_hz=1210,
            snr_db=-12,
            dt_s=0.2,
            message="CQ JA1ABC PM95",
            collector="test",
        )
        assert insert_spot(conn, s) is True
        assert insert_spot(conn, s) is False


class TestHeartbeat:
    def test_upsert_single_row(self, conn):
        from shack_mcp.store.db import heartbeat

        heartbeat(conn, "aprs", pid=123, state={"freq_hz": 144_390_000})
        heartbeat(conn, "aprs", pid=123, state={"freq_hz": 145_825_000})
        rows = conn.execute(
            "SELECT collector, state_json FROM collector_heartbeats"
        ).fetchall()
        assert len(rows) == 1
        assert "145825000" in rows[0][1]
