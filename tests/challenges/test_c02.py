"""Challenge 02 acceptance tests. Run: pytest -m challenge -k c02"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from challenges.c02_replay_and_radius import sleep_intervals, stations_within
from shack_mcp.collectors.replay import ReplayCollector
from shack_mcp.store.db import connect, init_db

pytestmark = pytest.mark.challenge

FIXTURE = Path(__file__).parents[2] / "fixtures" / "aprs" / "bay_hour.jsonl"


def test_sleep_intervals():
    assert sleep_intervals([0.0, 4.0, 10.0], speed=1.0) == [0.0, 4.0, 6.0]
    assert sleep_intervals([0.0, 30.0, 90.0], speed=60.0) == [0.0, 0.5, 1.0]
    assert sleep_intervals([5.0, 35.0], speed=0.0) == [0.0, 0.0]


def test_stations_within(tmp_path):
    conn = connect(tmp_path / "c02.db")
    init_db(conn)
    ReplayCollector(conn, fixture=FIXTURE, speed=0.0).work()
    since = datetime.now(UTC) - timedelta(hours=2)

    close = stations_within(conn, 37.7517, -122.4383, 5.0, since)
    assert "N6WX-1" in close
    assert "KJ6HB-11" not in close  # the balloon is far east

    everything = stations_within(conn, 37.7517, -122.4383, 500.0, since)
    assert "KJ6HB-11" in everything
