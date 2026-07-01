"""Replay collector: fixtures → DB with a scalable clock. The zero-hardware path."""

from pathlib import Path

import pytest

from shack_mcp.collectors.replay import ReplayCollector, sleep_intervals
from shack_mcp.store.db import connect, init_db

FIXTURE = Path(__file__).parent.parent / "fixtures" / "aprs" / "bay_hour.jsonl"


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "replay.db")
    init_db(c)
    yield c
    c.close()


class TestSleepIntervals:
    def test_realtime(self):
        assert sleep_intervals([0.0, 4.0, 10.0], speed=1.0) == [0.0, 4.0, 6.0]

    def test_scaled_60x(self):
        assert sleep_intervals([0.0, 30.0, 90.0], speed=60.0) == [0.0, 0.5, 1.0]

    def test_instant(self):
        assert sleep_intervals([0.0, 30.0, 90.0], speed=0.0) == [0.0, 0.0, 0.0]


class TestReplay:
    def test_instant_replay_ingests_fixture_with_dedupe(self, conn):
        collector = ReplayCollector(conn, fixture=FIXTURE, speed=0.0)
        n = collector.work()
        # 20 fixture lines, 2 digipeated duplicates -> 18 rows
        rows = conn.execute("SELECT COUNT(*) FROM aprs_frames").fetchone()[0]
        assert rows == 18
        assert n == 18

    def test_replay_is_idempotent(self, conn):
        ReplayCollector(conn, fixture=FIXTURE, speed=0.0).work()
        second = ReplayCollector(conn, fixture=FIXTURE, speed=0.0).work()
        rows = conn.execute("SELECT COUNT(*) FROM aprs_frames").fetchone()[0]
        assert rows == 18
        assert second == 0  # everything deduped on the second run

    def test_paced_replay_sleeps_scaled(self, conn):
        naps: list[float] = []
        collector = ReplayCollector(
            conn, fixture=FIXTURE, speed=60.0, sleep_fn=naps.append
        )
        collector.work()
        # first frame sleeps 0; spacing 4.2 s at 60x -> 0.07 s
        assert naps[0] == 0.0
        assert naps[1] == pytest.approx(4.2 / 60)

    def test_heartbeat_written(self, conn):
        ReplayCollector(conn, fixture=FIXTURE, speed=0.0).work()
        row = conn.execute(
            "SELECT collector, state_json FROM collector_heartbeats"
        ).fetchone()
        assert row is not None
        assert row[0] == "replay"
