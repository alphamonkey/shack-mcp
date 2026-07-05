"""Pass prediction over the real TLE fixture, pinned to a fixed window.

Determinism note (Lesson 02 rhymes): the fixture TLE + a hardcoded start
time make every assertion reproducible. Never predict from now() in a test.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from shack_mcp.sky.passes import elevation_crossings, predict_passes, store_passes
from shack_mcp.sky.tle_source import parse_tle
from shack_mcp.store.db import connect, init_db

FIXTURE = Path(__file__).parent.parent / "fixtures" / "tle" / "amateur.tle"
START = datetime(2026, 7, 5, 0, 0, tzinfo=UTC)  # fixture epoch day
QTH = dict(lat=37.75, lon=-122.45, alt_m=30.0)  # test coords, not anyone's home


@pytest.fixture(scope="module")
def iss():
    return next(t for t in parse_tle(FIXTURE.read_text()) if t.norad_id == 25544)


class TestElevationCrossings:
    def test_single_triangle_pass(self):
        samples = [(0.0, -5.0), (60.0, 5.0), (120.0, -5.0)]
        assert elevation_crossings(samples, threshold=0.0) == [(30.0, 90.0)]

    def test_interpolation_is_linear(self):
        samples = [(0.0, -1.0), (10.0, 3.0)]  # crosses 0 at t=2.5
        # rising edge only -> incomplete, no pass
        assert elevation_crossings(samples, threshold=0.0) == []
        samples += [(20.0, -1.0)]  # falls back through 0 at t=17.5
        assert elevation_crossings(samples, threshold=0.0) == [(2.5, 17.5)]

    def test_pass_in_progress_at_start_is_dropped(self):
        samples = [(0.0, 20.0), (60.0, -5.0)]
        assert elevation_crossings(samples, threshold=0.0) == []

    def test_two_passes(self):
        samples = [(0, -1), (10, 1), (20, -1), (30, -1), (40, 1), (50, -1)]
        crossings = elevation_crossings([(float(t), float(e)) for t, e in samples], 0.0)
        assert len(crossings) == 2


class TestPredictPasses:
    def test_iss_passes_in_a_day(self, iss):
        passes = predict_passes(iss, **QTH, start=START, hours=24.0)
        assert passes, "ISS should pass over the Bay Area at least once a day"
        for p in passes:
            assert p.aos_utc < p.tca_utc < p.los_utc
            assert 10.0 <= p.max_el_deg <= 90.0
            assert 0.0 <= p.aos_az_deg < 360.0
            assert 0.0 <= p.los_az_deg < 360.0
            assert p.los_utc - p.aos_utc < timedelta(minutes=15)
            assert p.norad_id == 25544
            assert p.tle_epoch == iss.epoch

    def test_pass_id_is_norad_and_aos_minute(self, iss):
        p = predict_passes(iss, **QTH, start=START, hours=24.0)[0]
        assert p.pass_id == f"25544:{p.aos_utc:%Y%m%dT%H%M}"

    def test_min_elevation_filters(self, iss):
        low = predict_passes(iss, **QTH, start=START, hours=24.0, min_elevation_deg=5.0)
        high = predict_passes(iss, **QTH, start=START, hours=24.0, min_elevation_deg=40.0)
        assert len(high) <= len(low)
        assert all(p.max_el_deg >= 40.0 for p in high)

    def test_crossings_agree_with_skyfield(self, iss):
        # The c04 challenge algorithm, validated against the real ephemeris:
        # sample elevation on a coarse grid around the first pass and check
        # the interpolated AOS/LOS land within one grid step of skyfield's.
        from shack_mcp.sky.passes import elevation_at

        p = predict_passes(iss, **QTH, start=START, hours=24.0)[0]
        t0 = p.aos_utc - timedelta(minutes=5)
        samples = [
            (30.0 * i, elevation_at(iss, **QTH, at=t0 + timedelta(seconds=30 * i)))
            for i in range(40)
        ]
        (aos_s, los_s), = elevation_crossings(samples, threshold=10.0)
        assert abs((t0 + timedelta(seconds=aos_s)) - p.aos_utc) < timedelta(seconds=30)
        assert abs((t0 + timedelta(seconds=los_s)) - p.los_utc) < timedelta(seconds=30)


class TestStorePasses:
    def test_store_is_idempotent_per_pass_id(self, iss, tmp_path):
        conn = connect(tmp_path / "p.db")
        init_db(conn)
        passes = predict_passes(iss, **QTH, start=START, hours=24.0)
        assert store_passes(conn, passes) == len(passes)
        store_passes(conn, passes)  # recompute happens all the time
        n = conn.execute("SELECT COUNT(*) FROM passes").fetchone()[0]
        assert n == len(passes)
        conn.close()
