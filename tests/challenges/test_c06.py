"""Challenge 06 acceptance tests. Run: pytest -m challenge -k c06"""

from datetime import UTC, datetime

import pytest

from challenges.c06_slots_and_rotation import next_slot_start, rotation_band

pytestmark = pytest.mark.challenge

T = datetime(2026, 7, 7, 12, 0, 7, tzinfo=UTC)


class TestNextSlotStart:
    def test_mid_slot(self):
        assert next_slot_start(T, 15) == T.replace(second=15)

    def test_exact_boundary_is_now(self):
        b = T.replace(second=45)
        assert next_slot_start(b, 15) == b

    def test_microsecond_late_waits_a_full_slot(self):
        b = T.replace(second=45, microsecond=1)
        assert next_slot_start(b, 15) == datetime(2026, 7, 7, 12, 1, 0, tzinfo=UTC)

    def test_wspr_even_minutes(self):
        t = datetime(2026, 7, 7, 12, 3, 59, tzinfo=UTC)
        assert next_slot_start(t, 120) == datetime(2026, 7, 7, 12, 4, tzinfo=UTC)
        t = datetime(2026, 7, 7, 12, 4, 0, 1, tzinfo=UTC)
        assert next_slot_start(t, 120) == datetime(2026, 7, 7, 12, 6, tzinfo=UTC)

    def test_result_is_aware_utc(self):
        assert next_slot_start(T, 15).tzinfo is not None


class TestRotationBand:
    BANDS = ["40m", "20m", "15m", "10m"]

    def test_walks_bands_with_dwell(self):
        seq = [rotation_band(self.BANDS, i, dwell_slots=3) for i in range(12)]
        assert seq[:3] == ["40m"] * 3
        assert seq[3:6] == ["20m"] * 3

    def test_wraps_around(self):
        assert rotation_band(self.BANDS, 12, dwell_slots=3) == "40m"

    def test_parked_wins(self):
        assert rotation_band(self.BANDS, 7, 3, parked="10m") == "10m"

    def test_empty_bands(self):
        with pytest.raises(ValueError):
            rotation_band([], 0, 3)
