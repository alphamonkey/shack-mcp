"""Challenge 05 acceptance tests. Run: pytest -m challenge -k c05"""

from datetime import UTC, datetime, timedelta

import pytest

from challenges.c05_arbitration import lease_decision, overlaps

pytestmark = pytest.mark.challenge

T = datetime(2026, 7, 6, 12, 0, tzinfo=UTC)


def _m(minutes: float) -> datetime:
    return T + timedelta(minutes=minutes)


class TestLeaseDecision:
    def test_free_device(self):
        assert lease_decision(None, None, None, "aprs", 50) == "grant"

    def test_reacquire_own_lease(self):
        assert lease_decision("aprs", 50, 3.0, "aprs", 50) == "grant"

    def test_stale_holder_is_stolen(self):
        assert lease_decision("aprs", 50, 61.0, "hfmon", 30) == "grant"

    def test_stale_boundary_is_exactly_sixty(self):
        assert lease_decision("aprs", 50, 60.0, "hfmon", 30) == "grant"
        assert lease_decision("aprs", 50, 59.9, "hfmon", 30) == "wait"

    def test_outranking_requests_preempt(self):
        assert lease_decision("aprs", 50, 3.0, "scheduler", 90) == "preempt"

    def test_equal_priority_waits(self):
        assert lease_decision("aprs", 50, 3.0, "other", 50) == "wait"

    def test_lower_priority_waits(self):
        assert lease_decision("scheduler", 90, 3.0, "aprs", 50) == "wait"

    def test_own_lease_beats_staleness_check(self):
        # Reclaiming your own lease is a grant even if you look stale —
        # you're obviously alive, you're asking.
        assert lease_decision("aprs", 50, 120.0, "aprs", 50) == "grant"


class TestOverlaps:
    def test_disjoint(self):
        assert overlaps(_m(0), 60, _m(5), 60) is False

    def test_identical(self):
        assert overlaps(_m(0), 60, _m(0), 60) is True

    def test_contained(self):
        assert overlaps(_m(0), 600, _m(3), 60) is True

    def test_partial_either_order(self):
        assert overlaps(_m(0), 120, _m(1), 120) is True
        assert overlaps(_m(1), 120, _m(0), 120) is True

    def test_touching_endpoints_are_legal(self):
        assert overlaps(_m(0), 60, _m(1), 60) is False
        assert overlaps(_m(1), 60, _m(0), 60) is False
