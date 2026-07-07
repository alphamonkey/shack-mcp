"""M6 MCP surface: spot search, band activity, park/resume, bandplan resource."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from shack_mcp.models import Spot, spot_id
from shack_mcp.store.db import connect, init_db, insert_spot


def _spot(minutes_ago: float, band: str, mode: str, call: str, snr: float) -> Spot:
    slot = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    msg = f"CQ {call} FN42"
    dial = 14_074_000 if band == "20m" else 7_074_000
    return Spot(
        spot_id=spot_id(mode, slot, dial, msg), mode=mode, slot_utc=slot,
        band=band, dial_freq_hz=dial, audio_freq_hz=1500, snr_db=snr,
        dt_s=0.1, message=msg, collector="hfmonitor", de_call=call, grid="FN42",
    )


@pytest.fixture()
def m6_db(tmp_path, monkeypatch):
    db = tmp_path / "m6.db"
    conn = connect(db)
    init_db(conn)
    for s in (
        _spot(5, "20m", "ft8", "W1ABC", -9),
        _spot(10, "20m", "ft8", "K6XYZ", 3),
        _spot(15, "40m", "wspr", "EA1AA", -21),
    ):
        insert_spot(conn, s)
    conn.close()
    monkeypatch.setenv("SHACK_DB_PATH", str(db))
    return db


def test_search_spots_filters(m6_db):
    from shack_mcp.server.app import search_spots

    assert len(search_spots(since_hours=1.0)) == 3
    assert len(search_spots(since_hours=1.0, band="20m")) == 2
    assert search_spots(since_hours=1.0, mode="wspr")[0]["de_call"] == "EA1AA"
    assert search_spots(since_hours=1.0, de_call="W1ABC")[0]["snr_db"] == -9


def test_band_activity_aggregates(m6_db):
    from shack_mcp.server.app import get_band_activity

    rows = get_band_activity(since_hours=1.0)
    assert rows[0]["band"] == "20m" and rows[0]["spots"] == 2
    assert rows[0]["stations"] == 2 and rows[0]["best_snr_db"] == 3


def test_park_band_validates_and_enqueues(m6_db):
    from shack_mcp.server.app import park_band, resume_rotation

    with pytest.raises(ValueError, match="11m"):
        park_band("11m")

    out = park_band("20m")
    assert out["status"] == "pending"
    resume = resume_rotation()

    conn = connect(m6_db)
    rows = conn.execute("SELECT target, verb FROM commands ORDER BY command_id").fetchall()
    conn.close()
    assert rows == [("hfmonitor", "park_band"), ("hfmonitor", "resume_rotation")]
    assert resume["command_id"] != out["command_id"]


def test_bandplan_resource(m6_db):
    from shack_mcp.server.app import bandplan_resource

    doc = json.loads(bandplan_resource())
    assert doc["ft8_dial_hz"]["20m"] == 14_074_000
    assert doc["satellite_hz"]["ISS"] == 145_825_000
