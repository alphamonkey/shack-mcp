"""Doppler: the sign convention is the whole game.

Approaching satellite -> negative range rate -> positive shift (you tune
HIGH at AOS, ride down through the dial to LOW at LOS). ISS at 145.8 MHz
swings roughly +/-3.5 kHz — one FM channel width, which is why packet
works unadjusted but SSB satellites make you retune constantly.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from shack_mcp.sky.doppler import doppler_shift_hz, range_rate_m_s, slant_range_km
from shack_mcp.sky.passes import predict_passes
from shack_mcp.sky.tle_source import parse_tle

FIXTURE = Path(__file__).parent.parent / "fixtures" / "tle" / "amateur.tle"
START = datetime(2026, 7, 5, 0, 0, tzinfo=UTC)
QTH = dict(lat=37.75, lon=-122.45, alt_m=30.0)
ISS_FREQ = 145_800_000


@pytest.fixture(scope="module")
def iss():
    return next(t for t in parse_tle(FIXTURE.read_text()) if t.norad_id == 25544)


@pytest.fixture(scope="module")
def first_pass(iss):
    return predict_passes(iss, **QTH, start=START, hours=24.0)[0]


def test_approaching_at_aos_means_positive_shift(iss, first_pass):
    shift = doppler_shift_hz(iss, **QTH, at=first_pass.aos_utc, freq_hz=ISS_FREQ)
    assert 1000 < shift < 4500  # a few kHz high, never more than ~3.5k for ISS


def test_receding_at_los_means_negative_shift(iss, first_pass):
    shift = doppler_shift_hz(iss, **QTH, at=first_pass.los_utc, freq_hz=ISS_FREQ)
    assert -4500 < shift < -1000


def test_near_zero_at_tca(iss, first_pass):
    # TCA is the closest point: range rate crosses zero there.
    shift = doppler_shift_hz(iss, **QTH, at=first_pass.tca_utc, freq_hz=ISS_FREQ)
    assert abs(shift) < 400


def test_range_rate_consistent_with_range_derivative(iss, first_pass):
    # d(range)/dt by finite difference should match the vector range rate.
    t = first_pass.aos_utc + timedelta(seconds=60)
    dt = 1.0
    r0 = slant_range_km(iss, **QTH, at=t)
    r1 = slant_range_km(iss, **QTH, at=t + timedelta(seconds=dt))
    finite = (r1 - r0) * 1000.0 / dt
    exact = range_rate_m_s(iss, **QTH, at=t + timedelta(seconds=dt / 2))
    assert finite == pytest.approx(exact, rel=0.01)


def test_shift_scales_with_frequency(iss, first_pass):
    at = first_pass.aos_utc
    vhf = doppler_shift_hz(iss, **QTH, at=at, freq_hz=145_800_000)
    uhf = doppler_shift_hz(iss, **QTH, at=at, freq_hz=437_800_000)
    assert uhf == pytest.approx(vhf * 437.8 / 145.8, rel=1e-6)
