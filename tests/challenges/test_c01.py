"""Challenge 01 acceptance tests. Run: pytest -m challenge -k c01"""

from datetime import UTC, datetime

import pytest

from challenges.c01_idempotency import frame_id, ingest
from shack_mcp.models import AprsFrame
from shack_mcp.store.db import connect, init_db

pytestmark = pytest.mark.challenge

T0 = datetime(2026, 7, 1, 12, 0, 5, tzinfo=UTC)


def test_frame_id_matches_reference_semantics():
    a = frame_id("K6XYZ-9", "!3745.00N/12225.00W>hello", T0)
    b = frame_id("K6XYZ-9", "!3745.00N/12225.00W>hello", T0.replace(second=20))
    c = frame_id("K6XYZ-9", "!3745.00N/12225.00W>hello", T0.replace(second=35))
    assert a == b, "same 30 s bucket must hash identically"
    assert a != c, "next bucket must differ"
    assert len(a) == 64 and int(a, 16) is not None


def test_ingest_is_idempotent(tmp_path):
    conn = connect(tmp_path / "c01.db")
    init_db(conn)
    frame = AprsFrame(
        frame_id=frame_id("K6XYZ-9", "payload", T0),
        received_at=T0,
        source_call="K6XYZ-9",
        dest="APRS",
        path="WIDE1-1",
        info="payload",
        lat=None,
        lon=None,
        altitude_m=None,
        symbol=None,
        comment=None,
        raw_hex=None,
        collector="challenge",
    )
    assert ingest(conn, frame) is True
    assert ingest(conn, frame) is False
    assert conn.execute("SELECT COUNT(*) FROM aprs_frames").fetchone()[0] == 1
