"""TLE layer: parse Celestrak 3-line sets, store idempotently, pick newest.

A TLE is a model fit, not a position — its epoch tells you how stale the
fit is, which is why (norad_id, epoch) is the natural unique key and why
"latest per satellite" is the query everything downstream wants.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from shack_mcp.sky.tle_source import Tle, parse_tle, store_tles, tle_epoch
from shack_mcp.store.db import connect, init_db
from shack_mcp.store.queries import latest_tles

FIXTURE = Path(__file__).parent.parent / "fixtures" / "tle" / "amateur.tle"

# Hand-built line 1: epoch field (cols 19-32) = 26185.50000000
# -> year 2026, day-of-year 185.5 -> 2026-07-04 12:00:00 UTC.
L1 = "1 25544U 98067A   26185.50000000  .00016717  00000-0  10270-3 0  9000"
L2 = "2 25544  51.6400 208.9163 0006317  69.9862  25.2906 15.49560532000000"


class TestParse:
    def test_epoch_field(self):
        assert tle_epoch(L1) == datetime(2026, 7, 4, 12, 0, 0, tzinfo=UTC)

    def test_epoch_1900s_window(self):
        # Two-digit years: 57-99 -> 1957-1999 (Sputnik era rule).
        old = L1[:18] + "98001.00000000" + L1[32:]
        assert tle_epoch(old).year == 1998

    def test_parse_three_line_set(self):
        tles = parse_tle(f"ISS (ZARYA)             \n{L1}\n{L2}\n")
        assert len(tles) == 1
        assert tles[0].name == "ISS (ZARYA)"  # padding stripped
        assert tles[0].norad_id == 25544
        assert tles[0].line1 == L1

    def test_parse_real_fixture(self):
        tles = parse_tle(FIXTURE.read_text())
        assert len(tles) == 93
        by_name = {t.name: t for t in tles}
        assert by_name["ISS (ZARYA)"].norad_id == 25544

    def test_garbage_rejected(self):
        with pytest.raises(ValueError, match="TLE"):
            parse_tle("NAME\nnot a line one\nnot a line two\n")


class TestStore:
    @pytest.fixture()
    def conn(self, tmp_path):
        c = connect(tmp_path / "tle.db")
        init_db(c)
        yield c
        c.close()

    def test_store_and_reload(self, conn):
        n = store_tles(conn, parse_tle(FIXTURE.read_text()))
        assert n == 93
        latest = latest_tles(conn)
        assert latest[25544].name == "ISS (ZARYA)"

    def test_same_epoch_is_ignored(self, conn):
        tles = parse_tle(FIXTURE.read_text())
        store_tles(conn, tles)
        assert store_tles(conn, tles) == 0  # idempotent re-fetch

    def test_newer_epoch_wins(self, conn):
        old = Tle(norad_id=25544, name="ISS (ZARYA)", epoch=tle_epoch(L1), line1=L1, line2=L2)
        store_tles(conn, [old])
        newer_l1 = L1[:18] + "26190.50000000" + L1[32:]
        newer = Tle(norad_id=25544, name="ISS (ZARYA)", epoch=tle_epoch(newer_l1), line1=newer_l1, line2=L2)
        assert store_tles(conn, [newer]) == 1  # different epoch: new row
        assert latest_tles(conn)[25544].line1 == newer_l1
