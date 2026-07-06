"""Challenge 04 acceptance tests. Run: pytest -m challenge -k c04"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from challenges.c04_orbits import doppler_from_ranges, elevation_crossings

pytestmark = pytest.mark.challenge

FIXTURE = Path(__file__).parents[2] / "fixtures" / "tle" / "amateur.tle"


class TestElevationCrossings:
    def test_symmetric_pass(self):
        samples = [(0.0, -10.0), (100.0, 10.0), (200.0, -10.0)]
        assert elevation_crossings(samples, threshold=0.0) == [(50.0, 150.0)]

    def test_interpolation_not_snapping(self):
        # crosses 5.0 exactly a quarter of the way through the first step
        samples = [(0.0, 4.0), (40.0, 8.0), (80.0, 4.0)]
        (aos, los), = elevation_crossings(samples, threshold=5.0)
        assert aos == pytest.approx(10.0)
        assert los == pytest.approx(70.0)

    def test_incomplete_passes_dropped(self):
        assert elevation_crossings([(0.0, 5.0), (60.0, -5.0)], 0.0) == []
        assert elevation_crossings([(0.0, -5.0), (60.0, 5.0)], 0.0) == []

    def test_sample_exactly_at_threshold_counts_as_above(self):
        # Grazing the threshold on the way up must not split the pass:
        # the (10, 0.0) sample is "above", so this is ONE pass, not a
        # zero-length phantom plus a second one.
        samples = [(0.0, -5.0), (10.0, 0.0), (20.0, 5.0), (30.0, -5.0)]
        assert elevation_crossings(samples, threshold=0.0) == [(10.0, 25.0)]

    def test_multiple_passes_stay_paired(self):
        samples = [
            (0.0, -1.0), (10.0, 1.0), (20.0, -1.0),
            (30.0, 1.0), (40.0, -1.0),
        ]
        crossings = elevation_crossings(samples, threshold=0.0)
        assert len(crossings) == 2
        for aos, los in crossings:
            assert aos < los


class TestDopplerFromRanges:
    def test_known_value(self):
        # 7 km closer after one second = -7000 m/s range rate at 145.8 MHz
        shift = doppler_from_ranges(0.0, 500.0, 1.0, 493.0, 145_800_000)
        assert shift == pytest.approx(3404.4, abs=0.5)

    def test_receding_is_negative(self):
        assert doppler_from_ranges(0.0, 493.0, 1.0, 500.0, 145_800_000) < 0

    def test_agrees_with_exact_vector_version(self):
        # Setup uses src helpers; your function only sees two range samples.
        from shack_mcp.sky.doppler import doppler_shift_hz, slant_range_km
        from shack_mcp.sky.passes import predict_passes
        from shack_mcp.sky.tle_source import parse_tle

        qth = dict(lat=37.75, lon=-122.45, alt_m=30.0)
        iss = next(t for t in parse_tle(FIXTURE.read_text()) if t.norad_id == 25544)
        start = datetime(2026, 7, 5, 0, 0, tzinfo=UTC)
        p = predict_passes(iss, **qth, start=start, hours=24.0)[0]

        t = p.aos_utc + timedelta(seconds=45)
        r0 = slant_range_km(iss, **qth, at=t)
        r1 = slant_range_km(iss, **qth, at=t + timedelta(seconds=1))
        mine = doppler_from_ranges(0.0, r0, 1.0, r1, 145_800_000)
        exact = doppler_shift_hz(
            iss, **qth, at=t + timedelta(seconds=0.5), freq_hz=145_800_000
        )
        assert mine == pytest.approx(exact, rel=0.01)
