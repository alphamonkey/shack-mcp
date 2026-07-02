"""Query layer: what the MCP tools call. Tested against a replayed fixture DB."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from shack_mcp.collectors.replay import ReplayCollector
from shack_mcp.store.db import connect, init_db
from shack_mcp.store.queries import aprs_stations, search_aprs, shack_status

FIXTURE = Path(__file__).parent.parent / "fixtures" / "aprs" / "bay_hour.jsonl"


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "q.db")
    init_db(c)
    ReplayCollector(c, fixture=FIXTURE, speed=0.0).work()
    yield c
    c.close()


def _hours_ago(h: float) -> datetime:
    return datetime.now(UTC) - timedelta(hours=h)


class TestSearchAprs:
    def test_recent_window_returns_frames(self, conn):
        rows = search_aprs(conn, since=_hours_ago(2))
        assert len(rows) == 18
        assert {"source_call", "received_at", "lat", "lon", "comment", "path"} <= set(
            rows[0]
        )

    def test_future_window_returns_nothing(self, conn):
        # Replay end-anchors to a floored 30 s boundary, so "very recent" is
        # ambiguous by up to 30 s. A future cutoff is unambiguously empty.
        future = datetime.now(UTC) + timedelta(minutes=1)
        assert search_aprs(conn, since=future) == []

    def test_callsign_filter_matches_base_call(self, conn):
        rows = search_aprs(conn, since=_hours_ago(2), callsign="K6XYZ")
        assert rows and all(r["source_call"].startswith("K6XYZ") for r in rows)

    def test_radius_filter(self, conn):
        # Centered on the WX station; the balloon drifts well outside 5 km.
        rows = search_aprs(
            conn, since=_hours_ago(2), center=(37.7517, -122.4383), radius_km=5.0
        )
        calls = {r["source_call"] for r in rows}
        assert "N6WX-1" in calls
        assert "KJ6HB-11" not in calls

    def test_limit(self, conn):
        assert len(search_aprs(conn, since=_hours_ago(2), limit=3)) == 3


class TestAprsStations:
    def test_distinct_stations_with_last_position(self, conn):
        stations = aprs_stations(conn, since=_hours_ago(2))
        by_call = {s["callsign"]: s for s in stations}
        assert by_call["K6XYZ-9"]["frames"] == 5
        # last heard position is the most recent one (mobile moved north)
        assert by_call["K6XYZ-9"]["lat"] == pytest.approx(37.8017, abs=0.001)

    def test_sorted_most_recent_first(self, conn):
        stations = aprs_stations(conn, since=_hours_ago(2))
        heard = [s["last_heard"] for s in stations]
        assert heard == sorted(heard, reverse=True)


class TestShackStatus:
    def test_reports_counts_and_collectors(self, conn):
        status = shack_status(conn)
        assert status["rows"]["aprs_frames"] == 18
        assert status["collectors"][0]["collector"] == "replay"
        assert status["collectors"][0]["alive"] is True
